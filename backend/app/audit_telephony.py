import os
from pathlib import Path
from collections import Counter
from datetime import datetime, timedelta, timezone
import re
import unicodedata

from pyxlsb import open_workbook
from sqlalchemy import select

from app.db import SessionLocal
from app.models import ExternalRecord
from app.productivity import cell_text, normalize_status, classify_telephony_record


SOURCE = Path(os.getenv("TELEPHONY_SPREADSHEET_PATH", "dados/telefonia.xlsb"))
LOCAL_TZ = timezone(timedelta(hours=-3))


def header_key(value):
    text = unicodedata.normalize("NFKD", cell_text(value))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-zA-Z0-9]", "", text).lower()


def get_value(row, index):
    if index is None or index >= len(row):
        return None
    return row[index]


def normalize_phone(phone, ddd=None):
    digits = re.sub(r"\D", "", cell_text(phone))
    area = re.sub(r"\D", "", cell_text(ddd))

    if not digits:
        return None

    if area and len(digits) in (8, 9):
        digits = area + digits

    if len(digits) < 8 or len(digits) > 15:
        return None

    return digits


def parse_datetime(value):
    if value in (None, ""):
        return None

    if isinstance(value, datetime):
        result = value
    else:
        text = cell_text(value)
        try:
            result = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None

    if result.tzinfo is None:
        result = result.replace(tzinfo=LOCAL_TZ)

    return result.astimezone(timezone.utc)


def parse_seconds(value):
    if value in (None, ""):
        return None

    try:
        return max(0, int(round(float(value))))
    except (TypeError, ValueError):
        text = cell_text(value)
        parts = text.split(":")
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


def load_depara(workbook):
    sheet = workbook.get_sheet("DePara Telefonia")
    rows = sheet.rows()
    mapping = {}
    indexes = None

    try:
        for row in rows:
            values = [cell.v for cell in row]

            if (
                len(values) >= 5
                and normalize_status(values[0]) == "STATUS"
                and normalize_status(values[1]) == "CLASSIFICACAO"
            ):
                headers = {
                    header_key(value): index
                    for index, value in enumerate(values)
                    if value not in (None, "")
                }

                status_idx = headers["status"]
                classification_idx = headers["classificacao"]
                criterion_idx = headers.get("criterioaplicado")
                operational_idx = next(
                    index
                    for index, value in enumerate(values)
                    if "BLACKLIST" in normalize_status(value)
                    and "PRODUTIVO" in normalize_status(value)
                )

                indexes = (
                    status_idx,
                    classification_idx,
                    criterion_idx,
                    operational_idx,
                )
                continue

            if indexes is None:
                continue

            status_idx, classification_idx, criterion_idx, operational_idx = indexes

            status = cell_text(get_value(values, status_idx))
            if not status:
                continue

            classification = cell_text(
                get_value(values, classification_idx)
            )
            criterion = cell_text(get_value(values, criterion_idx))
            operational = cell_text(
                get_value(values, operational_idx)
            ).upper()

            mapping[normalize_status(status)] = {
                "classification": classification,
                "criterion": criterion,
                "operational": operational,
            }

    finally:
        sheet.close()

    return mapping


def main():
    db = SessionLocal()
    workbook = None

    try:
        external_phones = set(
            db.scalars(
                select(ExternalRecord.phone_normalized)
                .where(ExternalRecord.phone_normalized.is_not(None))
                .distinct()
            ).all()
        )

        print("Abrindo planilha operacional em modo somente leitura...")
        workbook = open_workbook(SOURCE)

        mapping = load_depara(workbook)
        print("Status mapeados no de/para:", len(mapping))

        sheet = workbook.get_sheet("base")
        rows = sheet.rows()

        try:
            headers = [cell.v for cell in next(rows)]
        except StopIteration:
            raise RuntimeError("A aba base está vazia.")

        indexes = {
            header_key(value): index
            for index, value in enumerate(headers)
            if value not in (None, "")
        }

        required = [
            "datahora",
            "ddd",
            "telefone",
            "status",
            "classificacaofiltro",
            "tempochamadaseg",
        ]
        missing = [name for name in required if name not in indexes]

        if missing:
            raise RuntimeError(
                f"Colunas obrigatórias ausentes na aba base: {missing}"
            )

        call_groups = Counter()
        operational_classes = Counter()
        classification_filters = Counter()
        duration_buckets = Counter()
        duration_sum = Counter()
        duration_count = Counter()
        unmapped_statuses = Counter()

        unique_phones = set()
        matched_phones = set()
        phones_with_blacklist = set()
        latest_by_phone = {}

        total_rows = 0
        rows_without_phone = 0

        min_datetime = datetime.min.replace(tzinfo=timezone.utc)

        for row_number, row in enumerate(rows, start=2):
            values = [cell.v for cell in row]

            if not any(value not in (None, "") for value in values):
                continue

            total_rows += 1

            status = cell_text(
                get_value(values, indexes["status"])
            )
            normalized_status = normalize_status(status)

            ddd = get_value(values, indexes["ddd"])
            raw_phone = get_value(values, indexes["telefone"])
            phone = normalize_phone(raw_phone, ddd)

            entry = mapping.get(normalized_status)

            if entry:
                classification = entry["classification"]
                operational = entry["operational"]
            else:
                classification = cell_text(
                    get_value(
                        values,
                        indexes["classificacao_filtro"],
                    )
                )
                operational = "UNKNOWN"
                unmapped_statuses[status or "(vazio)"] += 1

            group = classify_telephony_record(
                classification,
                operational,
            )

            call_groups[group] += 1
            operational_classes[operational or "(vazio)"] += 1
            classification_filters[
                classification or "(vazio)"
            ] += 1

            seconds = parse_seconds(
                get_value(values, indexes["tempochamadaseg"])
            )

            if seconds is None:
                duration_buckets["Sem duração"] += 1
            else:
                duration_sum[group] += seconds
                duration_count[group] += 1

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

            if not phone:
                rows_without_phone += 1
                continue

            unique_phones.add(phone)

            if phone in external_phones:
                matched_phones.add(phone)

            if group == "BLACKLIST":
                phones_with_blacklist.add(phone)

            called_at = parse_datetime(
                get_value(values, indexes["datahora"])
            ) or min_datetime

            order_key = (called_at, row_number)

            current = latest_by_phone.get(phone)

            if current is None or order_key > current[0]:
                latest_by_phone[phone] = (
                    order_key,
                    group,
                    status,
                    seconds,
                )

    finally:
        if workbook is not None:
            workbook.close()
        db.close()

    # Classificação dos telefones únicos: o Black List tem prioridade.
    effective_by_phone = {}

    for phone, (_, latest_group, _, _) in latest_by_phone.items():
        if phone in phones_with_blacklist:
            effective_by_phone[phone] = "BLACKLIST"
        else:
            effective_by_phone[phone] = latest_group

    latest_all = Counter(effective_by_phone.values())
    external_groups = Counter()

    for phone in external_phones:
        if phone not in effective_by_phone:
            external_groups["SEM HISTÓRICO"] += 1
        else:
            external_groups[effective_by_phone[phone]] += 1

    external_total = len(external_phones)

    print("\n===== AUDITORIA DA PLANILHA =====")
    print("Chamadas lidas:", f"{total_rows:,}".replace(",", "."))
    print("Telefones sem número utilizável:", f"{rows_without_phone:,}".replace(",", "."))
    print("Status sem mapeamento:", sum(unmapped_statuses.values()))
    print("Telefones únicos no histórico:", f"{len(unique_phones):,}".replace(",", "."))
    print("Telefones únicos encontrados no sistema externo:", f"{len(matched_phones):,}".replace(",", "."))
    print("Telefones com alguma ocorrência de Black List:", f"{len(phones_with_blacklist):,}".replace(",", "."))

    print("\n===== CLASSIFICAÇÃO POR CHAMADA =====")
    for group, count in sorted(call_groups.items()):
        print(f"{group}: {count:,}".replace(",", "."))

    print("\n===== DURAÇÃO DAS CHAMADAS =====")
    for bucket, count in duration_buckets.items():
        print(f"{bucket}: {count:,}".replace(",", "."))

    print("\nDuração média por grupo:")
    for group in sorted(duration_sum):
        count = duration_count[group]
        average = duration_sum[group] / count if count else 0
        print(f"{group}: {average:.2f} segundos ({count:,} chamadas)".replace(",", "."))

    print("\n===== ÚLTIMO STATUS POR TELEFONE =====")
    for group, count in sorted(latest_all.items()):
        print(f"{group}: {count:,}".replace(",", "."))

    print("\n===== CLASSIFICAÇÃO SOBRE TODA A sistema externo =====")
    for group, count in sorted(external_groups.items()):
        percentage = count / external_total * 100 if external_total else 0
        print(
            f"{group}: {count:,} telefones ({percentage:.2f}%)".replace(",", ".")
        )

    print("\n===== STATUS SEM MAPEAMENTO =====")
    for status, count in unmapped_statuses.most_common(20):
        print(f"{status}: {count:,}".replace(",", "."))

    print("\nAuditoria concluída. Nenhum dado foi gravado ou alterado no banco.")


if __name__ == "__main__":
    main()