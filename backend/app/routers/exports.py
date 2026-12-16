import csv
from io import StringIO
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select, func, case
from sqlalchemy.orm import Session
from app.db import get_db
from app.models import Contact, DumpRecord, ExternalRecord, TelephonyRecord, User
from app.sync_telephony import sync_if_changed
from app.productivity import classify_dump_group, classify_dump_status
from app.security import require_roles

router = APIRouter(prefix="/api/exports", tags=["Exportação para mailing"])


@router.get("/mailing")
def export_mailing(
    min_rate: float = Query(
        50.0,
        ge=0,
        le=100,
        description="Taxa mínima de produtividade",
    ),
    min_attempts: int = Query(
        5,
        ge=1,
        le=1000,
        description="Quantidade mínima de chamadas",
    ),
    confirmed_only: bool = Query(
        True,
        description="Exportar somente telefones com localização confirmada",
    ),
    mailing_type: str = Query(
        "Produtivo",
        description="Tipo de mailing: CPC, Produtivo ou Outros",
    ),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "operator")),
):
    if mailing_type not in {"CPC", "Produtivo", "Outros"}:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=422,
            detail="Tipo de mailing inválido. Use CPC, Produtivo ou Outros.",
        )

    # Atualiza a base operacional somente se a planilha tiver mudado.
    sync_if_changed(db, user_id=user.id)

    output = StringIO()
    writer = csv.writer(output)

    writer.writerow([
        "telefone",
        "nome",
        "localizacao",
        "tentativas_historico",
        "tentativas_produtivas",
        "taxa_produtividade_percentual",
        "classificacao_atual",
        "categoria_atual",
        "ultimo_status_operacional",
    ])

    # Uma linha do sistema externo por telefone normalizado.
    external_ranked = (
        select(
            ExternalRecord.phone_normalized.label("phone"),
            ExternalRecord.client_name.label("external_name"),
            func.row_number().over(
                partition_by=ExternalRecord.phone_normalized,
                order_by=ExternalRecord.id.desc(),
            ).label("rn"),
        )
        .where(ExternalRecord.phone_normalized.is_not(None))
        .subquery("external_ranked")
    )

    external_base = (
        select(
            external_ranked.c.phone,
            external_ranked.c.external_name,
        )
        .where(external_ranked.c.rn == 1)
        .subquery("external_base")
    )

    # Última chamada de cada telefone.
    telephony_ranked = (
        select(
            TelephonyRecord.phone_normalized.label("phone"),
            TelephonyRecord.status_raw.label("status_raw"),
            TelephonyRecord.classification_filter.label("classification_filter"),
            TelephonyRecord.operational_class.label("operational_class"),
            func.row_number().over(
                partition_by=TelephonyRecord.phone_normalized,
                order_by=(
                    TelephonyRecord.called_at.desc().nulls_last(),
                    TelephonyRecord.id.desc(),
                ),
            ).label("rn"),
        )
        .where(TelephonyRecord.phone_normalized.is_not(None))
        .subquery("telephony_ranked")
    )

    latest = (
        select(
            telephony_ranked.c.phone,
            telephony_ranked.c.status_raw,
            telephony_ranked.c.classification_filter,
            telephony_ranked.c.operational_class,
        )
        .where(telephony_ranked.c.rn == 1)
        .subquery("latest_telephony")
    )

    # Quantidade de chamadas e de chamadas classificadas como produtivas.
    telephony_counts = (
        select(
            TelephonyRecord.phone_normalized.label("phone"),
            func.count(TelephonyRecord.id).label("total"),
            func.sum(
                case(
                    (TelephonyRecord.operational_class == "PRODUTIVO", 1),
                    else_=0,
                )
            ).label("productive"),
        )
        .where(TelephonyRecord.phone_normalized.is_not(None))
        .group_by(TelephonyRecord.phone_normalized)
        .subquery("telephony_counts")
    )

    # Bloqueio permanente: basta uma ocorrência histórica de Black List.
    blacklist_phones = (
        select(
            TelephonyRecord.phone_normalized.label("phone")
        )
        .where(
            TelephonyRecord.phone_normalized.is_not(None),
            TelephonyRecord.operational_class == "BLACKLIST",
        )
        .distinct()
        .subquery("blacklist_phones")
    )

    phone_group = case(
        (blacklist_phones.c.phone.is_not(None), "BLACKLIST"),
        (latest.c.phone.is_(None), "SEM_HISTORICO"),
        (latest.c.operational_class == "PRODUTIVO", "Produtivo"),
        (latest.c.operational_class == "CPC", "CPC"),
        else_="Outros",
    )

    statement = (
        select(
            external_base.c.phone.label("phone"),
            func.coalesce(
                Contact.name,
                external_base.c.external_name,
            ).label("name"),
            Contact.location_status.label("location"),
            func.coalesce(telephony_counts.c.total, 0).label("total"),
            func.coalesce(telephony_counts.c.productive, 0).label("productive"),
            phone_group.label("phone_group"),
            latest.c.classification_filter.label("category"),
            latest.c.status_raw.label("last_status"),
        )
        .select_from(
            external_base
            .outerjoin(
                Contact,
                Contact.phone_normalized == external_base.c.phone,
            )
            .outerjoin(
                telephony_counts,
                telephony_counts.c.phone == external_base.c.phone,
            )
            .outerjoin(
                latest,
                latest.c.phone == external_base.c.phone,
            )
            .outerjoin(
                blacklist_phones,
                blacklist_phones.c.phone == external_base.c.phone,
            )
        )
        .where(phone_group != "BLACKLIST")
        .order_by(external_base.c.phone)
    )

    if confirmed_only:
        statement = statement.where(
            Contact.location_status == "confirmed"
        )

    def write_contact(item):
        if item["phone_group"] != mailing_type:
            return

        total = int(item["total"] or 0)
        productive = int(item["productive"] or 0)

        if total < min_attempts:
            return

        rate = productive / total * 100 if total else 0

        # A taxa mínima vale somente para o mailing Produtivo.
        if mailing_type == "Produtivo" and rate <= min_rate:
            return

        writer.writerow([
            item["phone"] or "",
            item["name"] or "",
            item["location"] or "",
            total,
            productive,
            f"{rate:.1f}",
            item["phone_group"],
            item["category"] or "",
            item["last_status"] or "",
        ])

    for row in db.execute(statement).yield_per(2000):
        write_contact({
            "phone": row.phone,
            "name": row.name,
            "location": row.location,
            "total": row.total,
            "productive": row.productive,
            "phone_group": row.phone_group,
            "category": row.category,
            "last_status": row.last_status,
        })

    output.seek(0)

    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition":
                f'attachment; filename="mailing_{mailing_type.lower()}.csv"'
        },
    )