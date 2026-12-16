from __future__ import annotations
import os

import argparse
import hashlib
import json
import re
import shutil
import tempfile
import unicodedata
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from pyxlsb import open_workbook
from sqlalchemy import select, update, text, case
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.db import SessionLocal
from app.models import ImportBatch, TelephonyRecord, User
from app.productivity import cell_text, normalize_status, classify_telephony_record


SOURCE = Path(os.getenv("TELEPHONY_SPREADSHEET_PATH", "dados/telefonia.xlsb"))
BATCH_FILENAME = "SYNC_TELEPHONY_DAILY"
LOCK_ID = 846205193
BATCH_SIZE = 2500
LOCAL_TZ = timezone(timedelta(hours=-3))

HASH_FIELDS = (
    "datahora",
    "organizacao",
    "campanha",
    "idcampanha",
    "idcliente",
    "ddd",
    "telefone",
    "status",
    "dispositionid",
    "rota",
    "negociador",
    "horachamada",
    "horafimchamada",
    "tempochamada",
    "tempochamadaseg",
)


def header_key(value):
    value = unicodedata.normalize("NFKD", cell_text(value))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r"[^a-zA-Z0-9]", "", value).lower()


def normalize_phone(phone, ddd=None):
    digits = re.sub(r"\D", "", cell_text(phone))
    area = re.sub(r"\D", "", cell_text(ddd))

    if not digits:
        return None

    if area and len(digits) in (8, 9):
        digits = area + digits

    return digits if 8 <= len(digits) <= 15 else None


def parse_datetime(value):
    if value in (None, ""):
        return None

    parsed = None

    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, time.min)
    else:
        raw = cell_text(value)
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            for fmt in (
                "%d/%m/%Y %H:%M:%S",
                "%d/%m/%Y %H:%M",
                "%d/%m/%Y",
                "%Y-%m-%d %H:%M:%S",
            ):
                try:
                    parsed = datetime.strptime(raw, fmt)
                    break
                except ValueError:
                    continue

    if parsed is None:
        return None

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=LOCAL_TZ)

    return parsed.astimezone(timezone.utc)


def parse_seconds(value):
    if value in (None, ""):
        return None

    try:
        return max(0, int(round(float(value))))
    except (TypeError, ValueError):
        pass

    parts = cell_text(value).split(":")
    try:
        if len(parts) == 3:
            return max(
                0,
                int(parts[0]) * 3600
                + int(parts[1]) * 60
                + int(float(parts[2])),
            )
    except ValueError:
        pass

    return None


def value_at(values, indexes, key):
    idx = indexes.get(key)
    if idx is None or idx >= len(values):
        return None
    return values[idx]


def get_signature(path):
    stat = path.stat()
    return {
        "source_path": str(path),
        "source_size": stat.st_size,
        "source_mtime_ns": stat.st_mtime_ns,
    }


def same_signature(saved, current):
    return (
        saved.get("source_path") == current["source_path"]
        and saved.get("source_size") == current["source_size"]
        and saved.get("source_mtime_ns") == current["source_mtime_ns"]
    )


def stable_copy():
    """Copia o arquivo localmente apenas para ler um snapshot estável."""
    for _ in range(3):
        before = get_signature(SOURCE)

        handle = tempfile.NamedTemporaryFile(
            prefix="telephony_",
            suffix=".xlsb",
            delete=False,
        )
        temp_path = Path(handle.name)
        handle.close()

        try:
            shutil.copyfile(SOURCE, temp_path)
            after = get_signature(SOURCE)

            if same_signature(before, after):
                return temp_path, before
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise

        temp_path.unlink(missing_ok=True)

    raise RuntimeError(
        "A planilha mudou durante a cópia. Tente novamente depois que "
        "a atualização diária terminar."
    )


def load_depara(workbook):
    sheet = workbook.get_sheet("DePara Telefonia")
    mapping = {}
    mapping_rows = []

    try:
        header_indexes = None

        for row in sheet.rows():
            values = [cell.v for cell in row]

            if (
                len(values) >= 5
                and header_key(values[0]) == "status"
                and header_key(values[1]) == "classificacao"
            ):
                headers = {
                    header_key(value): idx
                    for idx, value in enumerate(values)
                    if value not in (None, "")
                }

                operational_idx = next(
                    (
                        idx for idx, value in enumerate(values)
                        if all(
                            name in normalize_status(value)
                            for name in (
                                "PRODUTIVO",
                                "IMPRODUTIVO",
                                "BLACKLIST",
                            )
                        )
                    ),
                    None,
                )

                if operational_idx is None:
                    raise RuntimeError(
                        "Não encontrei a coluna PRODUTIVO/IMPRODUTIVO/BLACKLIST."
                    )

                header_indexes = (
                    headers["status"],
                    headers["classificacao"],
                    headers.get("criterioaplicado"),
                    operational_idx,
                )
                continue

            if header_indexes is None:
                continue

            status_idx, class_idx, criterion_idx, operational_idx = header_indexes
            status = cell_text(values[status_idx] if status_idx < len(values) else None)

            if not status:
                continue

            classification = cell_text(
                values[class_idx] if class_idx < len(values) else None
            )
            criterion = cell_text(
                values[criterion_idx]
                if criterion_idx is not None and criterion_idx < len(values)
                else None
            )
            operational = normalize_status(
                values[operational_idx]
                if operational_idx < len(values)
                else None
            ).replace(" ", "")

            entry = {
                "status_raw": status,
                "classification": classification,
                "criterion": criterion,
                "operational": operational,
            }

            key = normalize_status(status)
            previous = mapping.get(key)

            if previous and (
                previous["classification"] != classification
                or previous["operational"] != operational
            ):
                raise RuntimeError(
                    "O de/para possui status diferentes que normalizam "
                    f"para a mesma chave: {status!r}. Corrija essa ambiguidade."
                )

            mapping[key] = entry
            mapping_rows.append(entry)

    finally:
        sheet.close()

    if not mapping:
        raise RuntimeError("Não foi possível ler o de/para da planilha.")

    #Regras especificas definidas para o projeto.
    manual_cpc_statuses = [
        "INFORMACAO_Desconhece Divida",
        "INFORMACAO_Alega Fraude",
        "RECADO NO TRABALHO COM",
    ]

    for raw_status in manual_cpc_statuses:
        entry = {
            "status_raw": raw_status,
            "classification": "CPC",
            "criterion": "REGRA MANUAL - CPC",
            "operational": "CPC",
        }

        mapping[normalize_status(raw_status)] = entry
        mapping_rows.append(entry)

    canonical = [
        {
            "status": row["status_raw"],
            "classification": row["classification"],
            "operational": row["operational"],
            "criterion": row["criterion"],
        }
        for row in sorted(mapping_rows, key=lambda item: item["status_raw"])
    ]

    mapping_hash = hashlib.sha256(
        json.dumps(
            canonical,
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()

    return mapping, mapping_rows, mapping_hash


def latest_completed_sync(db):
    batches = db.scalars(
        select(ImportBatch)
        .where(ImportBatch.filename == BATCH_FILENAME)
        .order_by(ImportBatch.id.desc())
        .limit(100)
    ).all()

    for batch in batches:
        try:
            summary = json.loads(batch.summary or "{}")
        except (TypeError, json.JSONDecodeError):
            continue

        if summary.get("status") == "COMPLETED":
            summary["_batch_id"] = batch.id
            return summary

    return None


def refresh_daily_summary_if_needed(db, summary=None, lock_already_held=False):
    """Atualiza o resumo sem manter requisições esperando outro processo."""
    # Não adquirir bloqueio quando não existe trabalho pendente.
    if not summary or summary.get("daily_summary_refreshed") is True:
        return False

    refresh_lock_db = None
    refresh_lock_acquired = False

    try:
        if not lock_already_held:
            refresh_lock_db = SessionLocal()

            refresh_lock_acquired = bool(
                refresh_lock_db.scalar(
                    text("SELECT pg_try_advisory_lock(:lock_id)"),
                    {"lock_id": LOCK_ID},
                )
            )

            # Outra sincronização está trabalhando. Não esperar.
            if not refresh_lock_acquired:
                return False

            summary = latest_completed_sync(db)

        if not summary or summary.get("daily_summary_refreshed") is True:
            return False

        batch_id = summary.get("_batch_id")
        if not batch_id:
            raise RuntimeError(
                "Não foi possível identificar o lote para atualizar o resumo."
            )

        with db.get_bind().connect().execution_options(
            isolation_level="AUTOCOMMIT"
        ) as connection:
            connection.execute(text(
                "REFRESH MATERIALIZED VIEW CONCURRENTLY "
                "telephony_phone_daily_summary"
            ))

        batch = db.get(ImportBatch, batch_id)
        if batch is None:
            raise RuntimeError(f"Lote {batch_id} não encontrado.")

        payload = json.loads(batch.summary or "{}")
        payload["daily_summary_refreshed"] = True
        batch.summary = json.dumps(payload, ensure_ascii=False)
        db.commit()

        return True

    finally:
        if refresh_lock_db is not None:
            try:
                if refresh_lock_acquired:
                    refresh_lock_db.execute(
                        text("SELECT pg_advisory_unlock(:lock_id)"),
                        {"lock_id": LOCK_ID},
                    )
                    refresh_lock_db.commit()
                else:
                    refresh_lock_db.rollback()
            finally:
                refresh_lock_db.close()



def apply_latest_depara(db, mapping):
    """Reclassifica o histórico preservando a Black List por telefone."""
    db.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_telephony_records_status_raw "
            "ON telephony_records (status_raw)"
        )
    )
    db.commit()

    statuses = db.scalars(
        select(TelephonyRecord.status_raw).distinct()
    ).all()

    updated = 0

    for raw_status in statuses:
        entry = mapping.get(normalize_status(raw_status))

        if entry is None:
            criterion = "STATUS SEM MAPEAMENTO"
            operational = "UNKNOWN"
        else:
            criterion = entry["criterion"] or None
            operational = entry["operational"]

        # Atualiza somente o texto do de/para, sem sobrescrever
        # a classificação original da planilha.
        db.execute(
            update(TelephonyRecord)
            .where(TelephonyRecord.status_raw == raw_status)
            .values(depara_text=criterion)
        )

        classifications = db.scalars(
            select(TelephonyRecord.classification_filter)
            .where(TelephonyRecord.status_raw == raw_status)
            .distinct()
        ).all()

        for classification in classifications:
            group = classify_telephony_record(
                classification,
                operational,
            )

            condition = (
                TelephonyRecord.status_raw == raw_status
            )

            if classification is None:
                condition = condition & (
                    TelephonyRecord.classification_filter.is_(None)
                )
            else:
                condition = condition & (
                    TelephonyRecord.classification_filter == classification
                )

            # Guarda a classificação original da chamada,
            # mesmo quando o telefone está bloqueado historicamente.
            db.execute(
                update(TelephonyRecord)
                .where(condition)
                .values(operational_class_original=group)
            )

            # Um bloqueio anterior nunca é removido automaticamente.
            if group != "BLACKLIST":
                condition = condition & (
                    TelephonyRecord.operational_class != "BLACKLIST"
                )

            result = db.execute(
                update(TelephonyRecord)
                .where(condition)
                .values(operational_class=group)
            )
            updated += max(result.rowcount or 0, 0)

    # Se um telefone possui alguma ocorrência histórica de Black List,
    # todas as chamadas desse telefone permanecem bloqueadas.
    blocked_phones = (
        select(TelephonyRecord.phone_normalized)
        .where(
            TelephonyRecord.operational_class == "BLACKLIST",
            TelephonyRecord.phone_normalized.is_not(None),
        )
        .distinct()
    )

    db.execute(
        update(TelephonyRecord)
        .where(
            TelephonyRecord.phone_normalized.in_(blocked_phones)
        )
        .values(operational_class="BLACKLIST")
    )

    db.commit()
    return updated


def upsert_telephony_chunk(db, chunk):
    """Insere chamadas e mantém a Black List bloqueada por telefone."""
    if not chunk:
        return 0

     # Preserva a classificação original antes de aplicar o bloqueio.
    unique_rows = {}
    for row in chunk:
        if not row.get("operational_class_original"):
            row["operational_class_original"] = row["operational_class"]

        unique_rows[row["row_hash"]] = row
    

    rows = list(unique_rows.values())
    hashes = [row["row_hash"] for row in rows]

    # Identifica quais chamadas já existem.
    existing_hashes = set(
        db.scalars(
            select(TelephonyRecord.row_hash).where(
                TelephonyRecord.row_hash.in_(hashes)
            )
        ).all()
    )

    inserted = sum(
        1 for row in rows
        if row["row_hash"] not in existing_hashes
    )

    # Telefones presentes neste lote.
    phones = {
        row["phone_normalized"]
        for row in rows
        if row["phone_normalized"]
    }

    # Telefones que aparecem como BLACKLIST neste lote.
    incoming_blacklist = {
        row["phone_normalized"]
        for row in rows
        if row["phone_normalized"]
        and row["operational_class"] == "BLACKLIST"
    }

    # Telefones já bloqueados no histórico do banco.
    existing_blacklist = set()
    if phones:
        existing_blacklist = set(
            db.scalars(
                select(TelephonyRecord.phone_normalized).where(
                    TelephonyRecord.phone_normalized.in_(phones),
                    TelephonyRecord.operational_class == "BLACKLIST",
                )
            ).all()
        )

    blocked_phones = incoming_blacklist | existing_blacklist

    # Se o telefone estiver bloqueado, todas as chamadas dele
    # permanecem bloqueadas, inclusive as já gravadas.
    if blocked_phones:
        for row in rows:
            if row["phone_normalized"] in blocked_phones:
                row["operational_class"] = "BLACKLIST"

        db.execute(
            update(TelephonyRecord)
            .where(
                TelephonyRecord.phone_normalized.in_(blocked_phones)
            )
            .values(operational_class="BLACKLIST")
        )

    # Insere novas chamadas ou atualiza a classificação das existentes.
    statement = pg_insert(TelephonyRecord).values(rows)
    excluded = statement.excluded

    db.execute(
        statement.on_conflict_do_update(
            index_elements=[TelephonyRecord.row_hash],
            set_={
                "classification_filter": excluded.classification_filter,
                "depara_text": excluded.depara_text,
                "operational_class_original": excluded.operational_class_original,
                "operational_class": case(
                    (
                        TelephonyRecord.operational_class == "BLACKLIST",
                        "BLACKLIST",
                    ),
                    else_=excluded.operational_class,
                ),
            },
        )
    )

    return inserted
def process_snapshot(
    db,
    snapshot_path,
    signature,
    user_id,
    apply,
    previous_summary=None,
):
    workbook = open_workbook(str(snapshot_path))
    batch = None
    total_rows = 0
    inserted_rows = 0
    missing_phone_rows = 0
    unmapped_rows = 0
    counts = Counter()
    duration_buckets = Counter()
    duration_sum = Counter()
    duration_count = Counter()

    try:
        mapping, mapping_rows, mapping_hash = load_depara(workbook)

        sheet = workbook.get_sheet("base")
        rows = sheet.rows()

        try:
            header_values = [cell.v for cell in next(rows)]
        except StopIteration:
            raise RuntimeError("A aba base está vazia.")

        indexes = {
            header_key(value): idx
            for idx, value in enumerate(header_values)
            if value not in (None, "")
        }

        required = ("datahora", "ddd", "telefone", "status", "tempochamadaseg","classificacaofiltro")
        missing = [key for key in required if key not in indexes]

        if missing:
            raise RuntimeError(f"Colunas obrigatórias ausentes: {missing}")

        if apply:
            if db.get(User, user_id) is None:
                raise RuntimeError(f"O usuário {user_id} não existe.")

            batch = ImportBatch(
                filename=BATCH_FILENAME,
                imported_by=user_id,
                total_rows=0,
                accepted_rows=0,
                rejected_rows=0,
                summary=json.dumps({
                    "status": "RUNNING",
                    **signature,
                }, ensure_ascii=False),
            )
            db.add(batch)
            db.commit()
            db.refresh(batch)

        chunk = []

        for row in rows:
            values = [cell.v for cell in row]

            if not any(value not in (None, "") for value in values):
                continue

            total_rows += 1
            status = cell_text(value_at(values, indexes, "status"))
            entry = mapping.get(normalize_status(status))

            classification = cell_text(
                value_at(values, indexes, "classificacaofiltro")
            )

            if entry is None:
                operational = "UNKNOWN"
                criterion = "STATUS SEM MAPEAMENTO"
                unmapped_rows += 1
            else:
                operational = entry["operational"]
                criterion = entry["criterion"]

            group = classify_telephony_record(classification, operational)
            counts[group] += 1

            seconds = parse_seconds(
                value_at(values, indexes, "tempochamadaseg")
            )

            if seconds is None:
                duration_buckets["Sem duração"] += 1
            else:
                if seconds <= 6:
                    duration_buckets["0–6 segundos"] += 1
                elif seconds <= 15:
                    duration_buckets["7–15 segundos"] += 1
                elif seconds <= 30:
                    duration_buckets["16–30 segundos"] += 1
                elif seconds <= 60:
                    duration_buckets["31–60 segundos"] += 1
                else:
                    duration_buckets["Mais de 60 segundos"] += 1

                duration_sum[group] += seconds
                duration_count[group] += 1

            ddd = value_at(values, indexes, "ddd")
            phone_raw = value_at(values, indexes, "telefone")
            normalized_phone = normalize_phone(phone_raw, ddd)

            if not normalized_phone:
                missing_phone_rows += 1

            if not apply:
                continue

            hash_payload = {
                key: cell_text(value_at(values, indexes, key))
                for key in HASH_FIELDS
            }
            row_hash = hashlib.sha256(
                json.dumps(
                    hash_payload,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest()

            chunk.append({
                "row_hash": row_hash,
                "source_batch_id": batch.id,
                "called_at": parse_datetime(
                    value_at(values, indexes, "datahora")
                ),
                "ddd": cell_text(ddd) or None,
                "phone_raw": cell_text(phone_raw) or None,
                "phone_normalized": normalized_phone,
                "status_raw": status or None,
                "classification_filter": classification,
                "operational_class": group,
                "depara_text": criterion or None,
                "call_duration_raw": cell_text(
                    value_at(values, indexes, "tempochamada")
                ) or None,
                "call_duration_sec": seconds,
                "call_started_raw": cell_text(
                    value_at(values, indexes, "horachamada")
                ) or None,
                "call_finished_raw": cell_text(
                    value_at(values, indexes, "horafimchamada")
                ) or None,
            })

            if len(chunk) >= BATCH_SIZE:
                inserted_rows += upsert_telephony_chunk(db, chunk)
                db.commit()
                chunk.clear()

        if apply and chunk:
            inserted_rows += upsert_telephony_chunk(db, chunk)
            db.commit()

    except Exception:
        db.rollback()
        raise
    finally:
        workbook.close()

    # Se a origem mudou durante o processamento, não marcamos a versão
    # como sincronizada. Uma nova consulta tentará sincronizar a versão atual.
    if get_signature(SOURCE) != signature:
        raise RuntimeError(
            "A planilha mudou durante a leitura. "
            "Execute novamente após o processo de atualização terminar."
        )

    updated_existing = 0

    if apply:
        previous_mapping_hash = (
            previous_summary.get("mapping_hash")
            if previous_summary else None
        )

        has_unclassified_original = db.scalar(
            select(TelephonyRecord.id)
            .where(TelephonyRecord.operational_class_original.is_(None))
            .limit(1)
        ) is not None

        if previous_mapping_hash != mapping_hash or has_unclassified_original:
            updated_existing = apply_latest_depara(db, mapping)

        batch = db.get(ImportBatch, batch.id)
        batch.total_rows = total_rows
        batch.accepted_rows = inserted_rows
        batch.rejected_rows = unmapped_rows
        batch.summary = json.dumps({
            "status": "COMPLETED",
            **signature,
            "mapping_hash": mapping_hash,
            "rows_read": total_rows,
            "rows_inserted": inserted_rows,
            "duplicates_skipped": total_rows - inserted_rows,
            "rows_without_phone": missing_phone_rows,
            "unmapped_statuses": unmapped_rows,
            "existing_rows_reclassified": updated_existing,
            "daily_summary_refreshed": False,
        }, ensure_ascii=False)
        db.commit()

    result = {
        "rows_read": total_rows,
        "rows_inserted": inserted_rows,
        "rows_without_phone": missing_phone_rows,
        "unmapped_statuses": unmapped_rows,
        "counts": dict(counts),
        "duration_buckets": dict(duration_buckets),
        "duration_average": {
            group: round(duration_sum[group] / duration_count[group], 2)
            for group in duration_sum
            if duration_count[group]
        },
    }

    return result


def sync_if_changed(db, user_id=1, force=False):
    """Usado pelo dashboard/exportação. Só lê a planilha inteira se mudou."""
    if not SOURCE.is_file():
        raise FileNotFoundError(f"Planilha da rede indisponível: {SOURCE}")

    current = get_signature(SOURCE)
    previous = latest_completed_sync(db)

    if not force and previous and same_signature(previous, current):
        refresh_daily_summary_if_needed(db, previous, lock_already_held=False)
        return {"changed": False, "message": "A planilha já está sincronizada."}

    lock_db = SessionLocal()
    snapshot = None
    lock_acquired = False

    try:
        lock_acquired = bool(
            lock_db.scalar(
                text("SELECT pg_try_advisory_lock(:lock_id)"),
                {"lock_id": LOCK_ID},
            )
        )

        # Outra execução já está sincronizando. Não bloquear o usuário.
        if not lock_acquired:
            return {
                "changed": False,
                "in_progress": True,
                "message": (
                    "Sincronização diária em andamento. "
                    "O painel continuará usando os últimos dados consolidados."
                ),
            }

        current = get_signature(SOURCE)
        previous = latest_completed_sync(db)

        if not force and previous and same_signature(previous, current):
            refresh_daily_summary_if_needed(db, previous, lock_already_held=True)
            return {"changed": False, "message": "A planilha já está sincronizada."}

        snapshot, stable_signature = stable_copy()
        previous = latest_completed_sync(db)

        # Se o arquivo já tinha sido sincronizado durante a espera pelo lock,
        # não varremos novamente um milhão de registros.
        if not force and previous and same_signature(previous, stable_signature):
            refresh_daily_summary_if_needed(db, previous, lock_already_held=True)
            return {"changed": False, "message": "A planilha já está sincronizada."}

        result = process_snapshot(
            db=db,
            snapshot_path=snapshot,
            signature=stable_signature,
            user_id=user_id,
            apply=True,
            previous_summary=previous,
        )
        completed_summary = latest_completed_sync(db)
        refresh_daily_summary_if_needed(
            db, completed_summary, lock_already_held=True
        )

        result["changed"] = True
        result["message"] = "Nova versão sincronizada."
        return result

    finally:
        if snapshot is not None:
            snapshot.unlink(missing_ok=True)

        try:
            if lock_acquired:
                lock_db.execute(
                    text("SELECT pg_advisory_unlock(:lock_id)"),
                    {"lock_id": LOCK_ID},
                )
                lock_db.commit()
            else:
                lock_db.rollback()
        finally:
            lock_db.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Grava no banco. Sem esta opção, executa somente uma simulação.",
    )
    parser.add_argument("--user-id", type=int, default=1)
    args = parser.parse_args()

    if not SOURCE.is_file():
        raise FileNotFoundError(f"Planilha da rede indisponível: {SOURCE}")

    snapshot, signature = stable_copy()
    db = SessionLocal()

    try:
        previous = latest_completed_sync(db)

        if args.apply:
            print("MODO GRAVAÇÃO: a versão atual será sincronizada no banco.")
            result = sync_if_changed(
                db,
                user_id=args.user_id,
                force=True,
            )
        else:
            print("MODO SIMULAÇÃO: nenhum registro será gravado.")
            result = process_snapshot(
                db=db,
                snapshot_path=snapshot,
                signature=signature,
                user_id=args.user_id,
                apply=False,
                previous_summary=previous,
            )

        print("\n===== RESUMO =====")
        print("Chamadas lidas:", f"{result['rows_read']:,}".replace(",", "."))
        if args.apply:
            print("Novas chamadas inseridas:", f"{result['rows_inserted']:,}".replace(",", "."))
        print("Sem telefone utilizável:", f"{result['rows_without_phone']:,}".replace(",", "."))
        print("Status sem mapeamento:", f"{result['unmapped_statuses']:,}".replace(",", "."))

        print("\nClassificação das chamadas:")
        for group in ("PRODUTIVO", "CPC", "BLACKLIST", "OUTROS"):
            print(
                f"{group}: {result['counts'].get(group, 0):,}".replace(",", ".")
            )

        print("\nDuração média por grupo:")
        for group, avg in result["duration_average"].items():
            print(f"{group}: {avg:.2f} segundos")

        if args.apply:
            print("\nSINCRONIZAÇÃO CONCLUÍDA.")
        else:
            print("\nSIMULAÇÃO CONCLUÍDA — o banco não foi alterado.")

    finally:
        db.close()
        snapshot.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
