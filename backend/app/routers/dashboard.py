from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy import (
    select, func, case, table, column,
    Boolean, BigInteger, Date, String,
)
from sqlalchemy.orm import Session
from app.db import get_db
from app.models import Contact, CallAttempt, ExternalRecord, DumpRecord, TelephonyRecord, User
from app.productivity import classify_dump_group
from app.security import get_current_user
from app.sync_telephony import sync_if_changed

LOCAL_TZ = ZoneInfo("America/Sao_Paulo")

router = APIRouter(prefix="/api/dashboard", tags=["Painel"])


@router.get("/summary")
def summary(
    data_inicial: date | None = Query(default=None),
    data_final: date | None = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if data_inicial and data_final and data_final < data_inicial:
        raise HTTPException(
            status_code=422,
            detail="A data final não pode ser anterior à data inicial.",
        )

    inicio_periodo = (
        datetime.combine(data_inicial, time.min, tzinfo=LOCAL_TZ)
        .astimezone(timezone.utc)
        if data_inicial else None
    )

    fim_periodo = (
        datetime.combine(
            data_final + timedelta(days=1),
            time.min,
            tzinfo=LOCAL_TZ,
        ).astimezone(timezone.utc)
        if data_final else None
    )

    sync_if_changed(db, user_id=user.id)
    
    contact_counts = db.execute(
        select(
            func.count(Contact.id),
            func.count(Contact.id).filter(
                Contact.location_status == "confirmed"
            ),
        )
    ).one()

    total_contacts = int(contact_counts[0] or 0)
    confirmed = int(contact_counts[1] or 0)

    # Total de registros importados do sistema externo.
    external_records = db.scalar(
        select(func.count(ExternalRecord.id))
    ) or 0 


     # Calcula o total e os registros produtivos em uma única consulta.    
    dump_counts = db.execute(
        select(
            func.count(DumpRecord.id),
            func.count(DumpRecord.id).filter(
                DumpRecord.productive.is_(True)
            ),
        )
    ).one()

    dump_total = int(dump_counts[0] or 0)
    dump_productive = int(dump_counts[1] or 0)
    
    dump_rate = (
        round(dump_productive / dump_total * 100, 1)
        if dump_total else None
    )
    # Consulta ao resumo diário, usando datas locais de São Paulo.
    daily_summary = table(
        "telephony_phone_daily_summary",
        column("phone_normalized", String),
        column("call_date", Date),
        column("total_calls", BigInteger),
        column("productive_calls", BigInteger),
        column("last_call_id", BigInteger),
        column("last_class_original", String),
        column("is_blacklisted", Boolean),
    )

    daily_filters = []

    if data_inicial is not None:
        daily_filters.append(daily_summary.c.call_date >= data_inicial)

    if data_final is not None:
        daily_filters.append(daily_summary.c.call_date <= data_final)

    # Total de chamadas e produtivas no período.
    telephony_counts = db.execute(
        select(
            func.coalesce(
                func.sum(daily_summary.c.total_calls), 0
            ),
            func.coalesce(
                func.sum(daily_summary.c.productive_calls), 0
            ),
        ).where(*daily_filters)
    ).one()

    telephony_total = int(telephony_counts[0] or 0)
    telephony_productive_calls = int(telephony_counts[1] or 0)

    telephony_productivity_rate = (
        round(telephony_productive_calls / telephony_total * 100, 1)
        if telephony_total else None
    )

    # Telefones únicos existentes no sistema externo.
    # Essa base continua acumulada, sem filtro de data.
    external_phones = (
        select(
            ExternalRecord.phone_normalized.label("phone")
        )
        .where(ExternalRecord.phone_normalized.is_not(None))
        .distinct()
        .subquery("external_phones")
    )

    

    # Última chamada de cada telefone dentro do período selecionado.
    ranked_telephony = (
        select(
            daily_summary.c.phone_normalized.label("phone"),
            daily_summary.c.last_class_original.label("status"),
            func.row_number().over(
                partition_by=daily_summary.c.phone_normalized,
                order_by=(
                    daily_summary.c.call_date.desc(),
                    daily_summary.c.last_call_id.desc(),
                ),
            ).label("rn"),
        )
        .where(
            daily_summary.c.phone_normalized.is_not(None),
            *daily_filters,
        )
        .subquery("ranked_telephony")
    )

    latest_telephony = (
        select(
            ranked_telephony.c.phone,
            ranked_telephony.c.status,
        )
        .where(ranked_telephony.c.rn == 1)
        .subquery("latest_telephony")
    )

    # Qualquer ocorrência histórica de Black List mantém o telefone bloqueado.
    # A Black List continua permanente e considera todo o histórico.
    blacklist_phones = (
        select(
            daily_summary.c.phone_normalized.label("phone")
        )
        .where(
            daily_summary.c.phone_normalized.is_not(None),
            daily_summary.c.is_blacklisted.is_(True),
        )
        .distinct()
        .subquery("blacklist_phones")
    )

    phone_group = case(
        (blacklist_phones.c.phone.is_not(None), "BLACKLIST"),
        (latest_telephony.c.phone.is_(None), "SEM_HISTORICO"),
        (latest_telephony.c.status == "PRODUTIVO", "PRODUTIVO"),
        (latest_telephony.c.status == "CPC", "CPC"),
        else_="OUTROS",
    )

    joined_phones = (
        external_phones
        .outerjoin(
            latest_telephony,
            external_phones.c.phone == latest_telephony.c.phone,
        )
        .outerjoin(
            blacklist_phones,
            external_phones.c.phone == blacklist_phones.c.phone,
        )
    )

    group_rows = db.execute(
        select(
            phone_group.label("phone_group"),
            func.count().label("quantity"),
        )
        .select_from(joined_phones)
        .group_by(phone_group)
    ).all()

    phone_counts = {
        "PRODUTIVO": 0,
        "CPC": 0,
        "BLACKLIST": 0,
        "OUTROS": 0,
        "SEM_HISTORICO": 0,
    }

    for group_name, quantity in group_rows:
        phone_counts[group_name] = int(quantity)

    # Total de telefones únicos sistema externo já contabilizados por categoria.
    external_phones_total = sum(phone_counts.values())

    # Apenas telefones do sistema externo com algum histórico operacional.
    matched_total = (
        external_phones_total - phone_counts["SEM_HISTORICO"]
    )

    matched_productive = phone_counts["PRODUTIVO"]
    matched_cpc = phone_counts["CPC"]
    matched_blacklist = phone_counts["BLACKLIST"]
    matched_others = phone_counts["OUTROS"]
    external_phones_without_history = phone_counts["SEM_HISTORICO"]

    # Percentuais calculados por telefone único com histórico.
    external_dump_productivity_rate = (
        round(matched_productive / matched_total * 100, 1)
        if matched_total else None
    )

    external_dump_cpc_rate = (
        round(matched_cpc / matched_total * 100, 2)
        if matched_total else None
    )

        # Percentuais sobre todos os telefones únicos do sistema externo.
    external_telephony_productive_rate = (
        round(matched_productive / external_phones_total * 100, 2)
        if external_phones_total else 0.0
    )

    external_telephony_cpc_rate = (
        round(matched_cpc / external_phones_total * 100, 2)
        if external_phones_total else 0.0
    )

    external_telephony_blacklist_rate = (
        round(matched_blacklist / external_phones_total * 100, 2)
        if external_phones_total else 0.0
    )

    external_telephony_others_rate = (
        round(matched_others / external_phones_total * 100, 2)
        if external_phones_total else 0.0
    )

    external_telephony_no_history_rate = (
        round(external_phones_without_history / external_phones_total * 100, 2)
        if external_phones_total else 0.0
    )

    external_telephony_coverage_rate = (
        round(matched_total / external_phones_total * 100, 1)
        if external_phones_total else None
    )
    # Mantidos para compatibilidade com clientes/API da versão inicial.
    legacy_valid = db.scalar(select(func.count(CallAttempt.id)).where(
        CallAttempt.outcome.in_(["answered", "no_answer", "busy", "voicemail"])
    )) or 0
    legacy_answered = db.scalar(select(func.count(CallAttempt.id)).where(CallAttempt.outcome == "answered")) or 0
    legacy_rate = round(legacy_answered / legacy_valid * 100, 1) if legacy_valid else None
    return {
        "total_contacts": total_contacts,
        "confirmed_contacts": confirmed,
        "external_productive_records": external_records,
        "external_productive_phones": external_phones_total,
        "dump_total_attempts": dump_total,
        "dump_productive_attempts": dump_productive,
        "dump_unproductive_attempts": dump_total - dump_productive,
        "dump_productivity_rate": dump_rate,
        "telephony_total_calls": telephony_total,
        "telephony_productive_calls":telephony_productive_calls,
        "telephony_productivity_rate": telephony_productivity_rate,
        "external_dump_total_attempts": matched_total,
        "external_dump_productive_attempts": matched_productive,
        "external_dump_cpc_attempts": matched_cpc,
        "external_dump_productivity_rate": external_dump_productivity_rate,
        "external_dump_cpc_rate": external_dump_cpc_rate,
        "external_dump_blacklist_phones": matched_blacklist,
        "external_dump_others_phones": matched_others,
        "external_phones_without_history": external_phones_without_history,
        "external_telephony_productive_rate": external_telephony_productive_rate,
        "external_telephony_cpc_rate": external_telephony_cpc_rate,
        "external_telephony_blacklist_rate": external_telephony_blacklist_rate,
        "external_telephony_coverage_rate": external_telephony_coverage_rate,
        "external_telephony_others_rate": external_telephony_others_rate,
        "external_telephony_no_history_rate": external_telephony_no_history_rate, 
        "valid_attempts": legacy_valid,
        "answered_attempts": legacy_answered,
        "overall_answer_rate": legacy_rate,
    }
