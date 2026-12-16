from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func, case
from sqlalchemy.orm import Session
from app.db import get_db
from app.models import Contact, CallAttempt, DumpRecord, TelephonyRecord, ExternalRecord, AuditLog, User
from app.schemas import AttemptCreate, LocationUpdate
from app.security import get_current_user, require_roles
from app.config import settings
from app.sync_telephony import sync_if_changed

router = APIRouter(prefix="/api", tags=["Telefones"])


@router.get("/contacts")
def list_contacts(
    q: str | None = None,
    status: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    # Verifica se a planilha diária da rede mudou.
    sync_if_changed(db, user_id=user.id)

    stmt = select(Contact)

    if q:
        stmt = stmt.where(
            (Contact.phone_normalized.contains(q))
            | (Contact.name.ilike(f"%{q}%"))
        )

    if status:
        stmt = stmt.where(Contact.location_status == status)

    # Lista única de telefones que possuem histórico operacional.
    phones_with_history = (
        select(
            TelephonyRecord.phone_normalized.label("phone")
        )
        .where(TelephonyRecord.phone_normalized.is_not(None))
        .distinct()
        .cte("phones_with_history")
        .prefix_with("MATERIALIZED")
    )

    # Prioriza contatos que possuem chamadas na telefonia.
    stmt = stmt.outerjoin(
        phones_with_history,
        phones_with_history.c.phone == Contact.phone_normalized,
    )

    rows = db.scalars(
    stmt.order_by(
        phones_with_history.c.phone.is_not(None).desc(),
        Contact.updated_at.desc(),
        Contact.id.desc(),
    )
    .offset(offset)
    .limit(limit)
    ).all()

    
    phones = list({
        contact.phone_normalized
        for contact in rows
        if contact.phone_normalized
    })

    stats = {}
    latest = {}
    blacklist_phones = set()

    if phones:
        # Quantidade de chamadas por telefone.
        stats_rows = db.execute(
            select(
                TelephonyRecord.phone_normalized,
                func.count(TelephonyRecord.id),
                func.sum(
                    case(
                        (
                            TelephonyRecord.operational_class_original == "PRODUTIVO",
                            1,
                        ),
                        else_=0,
                    )
                ),
            )
            .where(TelephonyRecord.phone_normalized.in_(phones))
            .group_by(TelephonyRecord.phone_normalized)
        ).all()

        stats = {
            phone: (int(total or 0), int(productive or 0))
            for phone, total, productive in stats_rows
        }

        # Última chamada de cada telefone.
        ranked = (
            select(
                TelephonyRecord.phone_normalized.label("phone"),
                TelephonyRecord.status_raw.label("last_status"),
                TelephonyRecord.classification_filter.label("classification"),
                TelephonyRecord.operational_class_original.label("operational_class"),
                func.row_number().over(
                    partition_by=TelephonyRecord.phone_normalized,
                    order_by=(
                        TelephonyRecord.called_at.desc().nulls_last(),
                        TelephonyRecord.id.desc(),
                    ),
                ).label("rn"),
            )
            .where(TelephonyRecord.phone_normalized.in_(phones))
            .subquery("ranked_contacts_telephony")
        )

        latest_rows = db.execute(
            select(
                ranked.c.phone,
                ranked.c.last_status,
                ranked.c.classification,
                ranked.c.operational_class,
            ).where(ranked.c.rn == 1)
        ).all()

        latest = {
            phone: {
                "last_status": last_status,
                "classification": classification,
                "operational_class": operational_class,
            }
            for phone, last_status, classification, operational_class
            in latest_rows
        }

        # Qualquer ocorrência histórica mantém o telefone bloqueado.
        blacklist_phones = set(
            db.scalars(
                select(TelephonyRecord.phone_normalized)
                .where(
                    TelephonyRecord.phone_normalized.in_(phones),
                    TelephonyRecord.operational_class == "BLACKLIST",
                )
                .distinct()
            ).all()
        )

    labels = {
        "PRODUTIVO": "Produtivo",
        "CPC": "CPC",
        "BLACKLIST": "Black List",
        "OUTROS": "Outros",
    }

    results = []

    for contact in rows:
        phone = contact.phone_normalized
        total, productive = stats.get(phone, (0, 0))
        rate = round(productive / total * 100, 1) if total else None

        history = latest.get(phone, {})
        is_blacklisted = phone in blacklist_phones

        if is_blacklisted:
            operational_class = "BLACKLIST"
        elif history:
            operational_class = history["operational_class"]
        else:
            operational_class = "SEM_HISTORICO"

        results.append({
            "id": contact.id,
            "phone_normalized": phone,
            "name": contact.name,
            "location_status": contact.location_status,
            "attempts_total": total,
            "attempts_productive": productive,
            "productivity_rate": rate,
            "priority": (
                contact.location_status == "confirmed"
                and not is_blacklisted
                and productive >= settings.min_attempts_for_priority
                and rate is not None
                and rate > 50
            ),
            "operational_class": operational_class,
            "operational_label": labels.get(
                operational_class,
                "Sem histórico",
            ),
            "last_status": history.get("last_status"),
            "classification_current": history.get("classification"),
            "is_blacklisted": is_blacklisted,
            "has_telephony_history": total > 0,
            # Campos antigos mantidos para compatibilidade.
            "attempts_valid": productive,
            "answered": 0,
            "answer_rate": rate,
        })

    return {"items": results, "limit": limit, "offset": offset}
@router.post("/attempts")
def create_attempt(data: AttemptCreate, db: Session = Depends(get_db),
                   user: User = Depends(require_roles("admin", "operator"))):
    contact = db.get(Contact, data.contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Telefone não encontrado.")
    attempt = CallAttempt(contact_id=data.contact_id, outcome=data.outcome,
        attempted_at=data.attempted_at or datetime.now(timezone.utc),
        operator_id=user.id, notes=data.notes)
    db.add(attempt)
    db.add(AuditLog(user_id=user.id, action="create_attempt", entity_type="contact",
                    entity_id=str(contact.id), details=f"Resultado: {data.outcome}"))
    db.commit()
    return {"ok": True, "id": attempt.id}


@router.patch("/contacts/{contact_id}/location")
def update_location(contact_id: int, data: LocationUpdate, db: Session = Depends(get_db),
                    user: User = Depends(require_roles("admin", "operator"))):
    contact = db.get(Contact, contact_id)
    if not contact:
        raise HTTPException(status_code=404, detail="Telefone não encontrado.")
    contact.location_status = data.status
    contact.location_confirmed_at = datetime.now(timezone.utc) if data.status == "confirmed" else None
    contact.location_confirmed_by = user.id if data.status == "confirmed" else None
    db.add(AuditLog(user_id=user.id, action="update_location", entity_type="contact",
                    entity_id=str(contact.id), details=f"Status: {data.status}"))
    db.commit()
    return {"ok": True, "location_status": contact.location_status}
