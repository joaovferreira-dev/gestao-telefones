from sqlalchemy import func, select, text

from app.db import SessionLocal
from app.models import DumpRecord
from app.productivity import is_productive_dump_status


BATCH_SIZE = 5000


def main():
    db = SessionLocal()
    processed = 0
    last_id = 0

    try:
        total = db.scalar(
            select(func.count()).select_from(DumpRecord)
        ) or 0

        print(f"Registros do Dump para revisar: {total:,}".replace(",", "."))

        while True:
            rows = db.execute(
                select(DumpRecord.id, DumpRecord.status_raw)
                .where(DumpRecord.id > last_id)
                .order_by(DumpRecord.id)
                .limit(BATCH_SIZE)
            ).all()

            if not rows:
                break

            updates = [
                {
                    "record_id": row.id,
                    "productive": is_productive_dump_status(row.status_raw),
                }
                for row in rows
            ]

            db.execute(
                text("""
                    UPDATE dump_records
                    SET productive = :productive
                    WHERE id = :record_id
                """),
                updates,
            )
            db.commit()

            processed += len(rows)
            last_id = rows[-1].id

            percent = processed / total * 100 if total else 100
            print(f"Progresso: {processed:,}/{total:,} ({percent:.1f}%)".replace(",", "."))

        productive = db.scalar(
            select(func.count())
            .select_from(DumpRecord)
            .where(DumpRecord.productive.is_(True))
        ) or 0

        print("\nRECALCULO CONCLUIDO")
        print(f"Total de tentativas: {total:,}".replace(",", "."))
        print(f"Tentativas produtivas: {productive:,}".replace(",", "."))
        print(f"Tentativas não produtivas: {total - productive:,}".replace(",", "."))
        print(
            "Taxa de produtividade: "
            f"{productive / total * 100:.2f}%"
            if total
            else "Taxa de produtividade: sem registros"
        )

    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()