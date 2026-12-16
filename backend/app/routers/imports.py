from __future__ import annotations

import csv
import hashlib
import json
import re
import unicodedata
from datetime import date, datetime, time, timezone
from io import BytesIO, StringIO
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from openpyxl import load_workbook
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AuditLog, Contact, ExternalRecord, DumpRecord, ImportBatch, User, utcnow
from app.productivity import cell_text, is_productive_dump_status
from app.security import require_roles

router = APIRouter(prefix="/api/imports", tags=["Importação"])
MAX_FILE_BYTES = 60 * 1024 * 1024
BATCH_SIZE = 1000
try:
    LOCAL_TZ = ZoneInfo("America/Sao_Paulo")
except ZoneInfoNotFoundError:  # Algumas instalações Windows não têm a base IANA instalada.
    LOCAL_TZ = timezone(timedelta(hours=-3), name="America/Sao_Paulo")


def normalize_header(value) -> str:
    text = unicodedata.normalize("NFKD", cell_text(value))
    plain = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    return re.sub(r"[^a-z0-9]", "", plain)


def normalize_phone(value, ddd=None) -> str | None:
    digits = re.sub(r"\D", "", cell_text(value))
    area = re.sub(r"\D", "", cell_text(ddd))
    if not digits:
        return None
    # Na base sistema externo, FONE geralmente é número local e DDD vem em coluna separada.
    if area and len(digits) in (8, 9):
        digits = area + digits
    if len(digits) < 8 or len(digits) > 15:
        return None
    return digits


def parse_datetime(value) -> datetime | None:
    if value in (None, ""):
        return None
    parsed = None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, time.min)
    else:
        text = cell_text(value)
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S"):
                try:
                    parsed = datetime.strptime(text, fmt)
                    break
                except ValueError:
                    continue
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=LOCAL_TZ)
    return parsed.astimezone(timezone.utc)


def row_hash(row: dict) -> str:
    canonical = json.dumps(
        {str(k): cell_text(v) for k, v in sorted(row.items())},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def prepare_rows(filename: str, raw: bytes):
    """Abre XLSX em modo somente leitura ou CSV como stream de dicionários."""
    close = lambda: None
    lower_name = filename.lower()
    if lower_name.endswith(".xlsx"):
        try:
            workbook = load_workbook(BytesIO(raw), read_only=True, data_only=True)
            worksheet = workbook.active
            iterator = worksheet.iter_rows(values_only=True)
            header_values = next(iterator, None)
        except Exception as exc:
            try:
                workbook.close()
            except Exception:
                pass
            raise HTTPException(status_code=400, detail="Não foi possível ler a planilha XLSX.") from exc
        if not header_values:
            workbook.close()
            raise HTTPException(status_code=400, detail="A planilha está vazia ou não tem cabeçalho.")
        headers = [normalize_header(value) for value in header_values]
        close = workbook.close

        def row_iter():
            for values in iterator:
                yield {key: (values[index] if index < len(values) else None)
                       for index, key in enumerate(headers) if key}

        return headers, row_iter(), close

    try:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252")
        sample = text[:8192]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel()
            if sample.count(";") > sample.count(","):
                dialect.delimiter = ";"
        iterator = csv.reader(StringIO(text), dialect)
        header_values = next(iterator, None)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Não foi possível ler o arquivo CSV.") from exc
    if not header_values:
        raise HTTPException(status_code=400, detail="O CSV está vazio ou não tem cabeçalho.")
    headers = [normalize_header(value) for value in header_values]

    def row_iter():
        for values in iterator:
            yield {key: (values[index] if index < len(values) else None)
                   for index, key in enumerate(headers) if key}

    return headers, row_iter(), close


def detect_source(headers: list[str]) -> str:
    available = set(headers)
    dump_required = {"datahora", "idcliente", "telefone", "status"}
    external_required = {"nomecliente", "nomecontrato", "ddd", "fone"}
    if dump_required.issubset(available):
        return "dump"
    if external_required.issubset(available):
        return "external"
    if available.intersection({"telefone", "phone", "telefonecelular", "celular"}):
        return "generic"
    raise HTTPException(
        status_code=400,
        detail=("Não reconheci o formato. A Base sistema externo deve conter as colunas NOME CLIENTE, "
                "NOME CONTRATO, DDD, FONE e STATUS DO TELEFONE; o Dump deve conter DataHora, "
                "IdCliente, Telefone e Status."),
    )


def _contact_values(contact_map: dict[str, str | None], batch_id: int) -> list[dict]:
    return [
        {"phone_normalized": phone, "name": (name[:200] if name else None), "source_batch_id": batch_id}
        for phone, name in contact_map.items()
    ]


def _upsert_contacts(db: Session, contact_map: dict[str, str | None], batch_id: int) -> None:
    values = _contact_values(contact_map, batch_id)
    if not values:
        return
    statement = pg_insert(Contact).values(values)
    statement = statement.on_conflict_do_update(
        index_elements=[Contact.phone_normalized],
        set_={
            "name": func.coalesce(statement.excluded.name, Contact.name),
            "updated_at": utcnow(),
        },
    )
    db.execute(statement)


def _flush_domain_rows(db: Session, source_type: str, records: list[dict], batch_id: int):
    if not records:
        return 0, 0, 0
    contact_map: dict[str, str | None] = {}
    for record in records:
        phone = record.get("phone_normalized")
        if phone:
            name =( record.get("contract_name") or record.get("name") or record.get("contract_name") )
            if phone not in contact_map or (contact_map[phone] is None and name):
                contact_map[phone] = name

    if source_type == "external":
        statement = pg_insert(ExternalRecord).values(records).on_conflict_do_nothing(index_elements=[ExternalRecord.row_hash])
        inserted_hashes = set(db.execute(statement.returning(ExternalRecord.row_hash)).scalars().all())
        imported_productive = 0  # A sistema externo cadastra telefones; a produtividade vem do cruzamento com a telefonia.
    else:
        statement = pg_insert(DumpRecord).values(records).on_conflict_do_nothing(index_elements=[DumpRecord.row_hash])
        inserted_hashes = set(db.execute(statement.returning(DumpRecord.row_hash)).scalars().all())
        productive_by_hash = {record["row_hash"]: record["productive"] for record in records}
        imported_productive = sum(1 for item_hash in inserted_hashes if productive_by_hash.get(item_hash, False))
    duplicates = len(records) - len(inserted_hashes)
    _upsert_contacts(db, contact_map, batch_id)
    return len(inserted_hashes), duplicates, imported_productive


@router.post("")
def import_spreadsheet(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator")),
):
    filename = file.filename or "arquivo"
    lower_filename = filename.lower()
    if not (lower_filename.endswith(".csv") or lower_filename.endswith(".xlsx")):
        raise HTTPException(status_code=400, detail="Envie um arquivo CSV ou XLSX.")
    raw = file.file.read()
    if len(raw) > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="Arquivo excede o limite de 60 MB.")

    close_reader = lambda: None
    try:
        headers, rows, close_reader = prepare_rows(lower_filename, raw)
        source_type = detect_source(headers)
        if source_type == "generic":
            phone_col = next(c for c in ("telefone", "phone", "telefonecelular", "celular") if c in headers)
            name_col = next((c for c in ("nome", "name", "contato") if c in headers), None)
        else:
            phone_col = "telefone" if source_type == "dump" else "fone"
            name_col = None

        batch = ImportBatch(filename=filename[:255], imported_by=user.id, total_rows=0)
        db.add(batch)
        db.flush()

        total_rows = accepted_rows = rejected_rows = duplicates = rows_without_phone = 0
        productive_rows_imported = nonproductive_rows_read = 0
        pending: list[dict] = []
        generic_contacts: dict[str, str | None] = {}

        def flush_pending():
            nonlocal accepted_rows, duplicates, productive_rows_imported
            if source_type == "generic":
                values = _contact_values(generic_contacts, batch.id)
                if values:
                    statement = pg_insert(Contact).values(values).on_conflict_do_nothing(index_elements=[Contact.phone_normalized])
                    inserted = set(db.execute(statement.returning(Contact.phone_normalized)).scalars().all())
                    accepted_rows += len(inserted)
                    duplicates += max(0, len(generic_contacts) - len(inserted))
                generic_contacts.clear()
            else:
                inserted, duplicated, productive_count = _flush_domain_rows(db, source_type, pending, batch.id)
                accepted_rows += inserted
                duplicates += duplicated
                productive_rows_imported += productive_count
                pending.clear()

        for row in rows:
            total_rows += 1
            if not any(cell_text(value) for value in row.values()):
                rejected_rows += 1
                continue

            if source_type == "external":
                ddd = cell_text(row.get("ddd")) or None
                raw_phone = cell_text(row.get("fone")) or None
                phone = normalize_phone(row.get("fone"), row.get("ddd"))
                if not phone:
                    rows_without_phone += 1
                mapped = {
                    "row_hash": row_hash(row),
                    "source_batch_id": batch.id,
                    "client_name": (cell_text(row.get("nomecliente")) or None),
                    "contract_name": (cell_text(row.get("nomecontrato")) or None),
                    "contract": (cell_text(row.get("contrato")) or None),
                    "cpf_cnpj_contract": (cell_text(row.get("cpfcnpjcontrato")) or None),
                    "gecobi": (cell_text(row.get("gecobi")) or None),
                    "registration_date": (cell_text(row.get("datacadastro")) or None),
                    "infoad": (cell_text(row.get("infoad")) or None),
                    "ddd": ddd,
                    "phone_raw": raw_phone,
                    "phone_normalized": phone,
                    "phone_type": (cell_text(row.get("tipodotelefone")) or None),
                    "phone_status": (cell_text(row.get("statusdotelefone")) or None),
                    "phone_observation": (cell_text(row.get("observacaotelefone")) or None),
                    "productive": False,
                    "imported_at": utcnow(),
                }
                pending.append(mapped)
                if len(pending) >= BATCH_SIZE:
                    flush_pending()
            elif source_type == "dump":
                raw_phone = cell_text(row.get("telefone")) or None
                phone = normalize_phone(row.get("telefone"))
                if not phone:
                    rows_without_phone += 1
                status = cell_text(row.get("status")) or "Sem status"
                mapped = {
                    "row_hash": row_hash(row),
                    "source_batch_id": batch.id,
                    "client_id": (cell_text(row.get("idcliente")) or None),
                    "attempted_at": parse_datetime(row.get("datahora")),
                    "datetime_raw": (cell_text(row.get("datahora")) or None),
                    "phone_raw": raw_phone,
                    "phone_normalized": phone,
                    "status_raw": status[:255],
                    "productive": is_productive_dump_status(status),
                    "imported_at": utcnow(),
                }
                if not mapped["productive"]:
                    nonproductive_rows_read += 1
                pending.append(mapped)
                if len(pending) >= BATCH_SIZE:
                    flush_pending()
            else:
                phone = normalize_phone(row.get(phone_col))
                if not phone:
                    rows_without_phone += 1
                    rejected_rows += 1
                    continue
                name = cell_text(row.get(name_col)) if name_col else ""
                if phone not in generic_contacts or (generic_contacts[phone] is None and name):
                    generic_contacts[phone] = name or None
                if len(generic_contacts) >= BATCH_SIZE:
                    flush_pending()

        if pending or generic_contacts:
            flush_pending()

        batch.total_rows = total_rows
        batch.accepted_rows = accepted_rows
        batch.rejected_rows = rejected_rows
        label = {"external": "Base sistema externo", "dump": "Dump de Chamadas", "generic": "Planilha simples"}[source_type]
        batch.summary = (
            f"tipo={source_type}; duplicados_ignorados={duplicates}; sem_telefone={rows_without_phone}; "
            f"linhas_produtivas_importadas={productive_rows_imported}; linhas_nao_produtivas_lidas={nonproductive_rows_read}"
        )
        db.add(AuditLog(
            user_id=user.id,
            action="import_spreadsheet",
            entity_type="import_batch",
            entity_id=str(batch.id),
            details=(f"Arquivo: {filename}; tipo: {label}; linhas: {total_rows}; aceitos: {accepted_rows}; "
                     f"rejeitados: {rejected_rows}; duplicados: {duplicates}; sem telefone: {rows_without_phone}"),
        ))
        db.commit()
        return {
            "batch_id": batch.id,
            "source_type": source_type,
            "source_label": label,
            "total_rows": total_rows,
            "accepted_rows": accepted_rows,
            "rejected_rows": rejected_rows,
            "duplicates_ignored": duplicates,
            "rows_without_phone": rows_without_phone,
            "productive_rows_imported": productive_rows_imported,
            "nonproductive_rows_read": nonproductive_rows_read,
            "max_file_size_mb": 60,
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="Falha na importação. A operação foi revertida; consulte o log do backend.") from exc
    finally:
        close_reader()
