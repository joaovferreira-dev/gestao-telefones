from datetime import datetime, timezone
from sqlalchemy import String, Integer, DateTime, ForeignKey, Boolean, Text, UniqueConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db import Base


def utcnow():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="consultant")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Contact(Base):
    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("phone_normalized", name="uq_contacts_phone_normalized"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    phone_normalized: Mapped[str] = mapped_column(String(20), index=True)
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    location_status: Mapped[str] = mapped_column(String(24), default="unconfirmed")
    location_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    location_confirmed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    source_batch_id: Mapped[int | None] = mapped_column(ForeignKey("import_batches.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    attempts: Mapped[list["CallAttempt"]] = relationship(back_populates="contact", cascade="all, delete-orphan")


class CallAttempt(Base):
    __tablename__ = "call_attempts"
    __table_args__ = (Index("ix_call_attempts_contact_date", "contact_id", "attempted_at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id", ondelete="CASCADE"), index=True)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    outcome: Mapped[str] = mapped_column(String(30))
    operator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    contact: Mapped[Contact] = relationship(back_populates="attempts")


class ImportBatch(Base):
    __tablename__ = "import_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    imported_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    total_rows: Mapped[int] = mapped_column(Integer, default=0)
    accepted_rows: Mapped[int] = mapped_column(Integer, default=0)
    rejected_rows: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(80))
    entity_type: Mapped[str] = mapped_column(String(80))
    entity_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ExternalRecord(Base):
    """Registro original da planilha de Telefones Produtivos sistema externo."""
    __tablename__ = "external_records"
    __table_args__ = (
        UniqueConstraint("row_hash", name="uq_external_records_row_hash"),
        Index("ix_external_records_phone_normalized", "phone_normalized"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    row_hash: Mapped[str] = mapped_column(String(64))
    source_batch_id: Mapped[int] = mapped_column(ForeignKey("import_batches.id"))
    client_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contract_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    contract: Mapped[str | None] = mapped_column(String(100), nullable=True)
    cpf_cnpj_contract: Mapped[str | None] = mapped_column(String(32), nullable=True)
    gecobi: Mapped[str | None] = mapped_column(String(100), nullable=True)
    registration_date: Mapped[str | None] = mapped_column(String(50), nullable=True)
    infoad: Mapped[str | None] = mapped_column(Text, nullable=True)
    ddd: Mapped[str | None] = mapped_column(String(5), nullable=True)
    phone_raw: Mapped[str | None] = mapped_column(String(40), nullable=True)
    phone_normalized: Mapped[str | None] = mapped_column(String(20), nullable=True)
    phone_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    phone_status: Mapped[str | None] = mapped_column(String(100), nullable=True)
    phone_observation: Mapped[str | None] = mapped_column(Text, nullable=True)
    productive: Mapped[bool] = mapped_column(Boolean, default=True)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DumpRecord(Base):
    """Registro original de cada tentativa da planilha Dump."""
    __tablename__ = "dump_records"
    __table_args__ = (
        UniqueConstraint("row_hash", name="uq_dump_records_row_hash"),
        Index("ix_dump_records_phone_normalized", "phone_normalized"),
        Index("ix_dump_records_attempted_at", "attempted_at"),
        Index("ix_dump_records_productive", "productive"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    row_hash: Mapped[str] = mapped_column(String(64))
    source_batch_id: Mapped[int] = mapped_column(ForeignKey("import_batches.id"))
    client_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    datetime_raw: Mapped[str | None] = mapped_column(String(100), nullable=True)
    phone_raw: Mapped[str | None] = mapped_column(String(40), nullable=True)
    phone_normalized: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status_raw: Mapped[str] = mapped_column(String(255))
    productive: Mapped[bool] = mapped_column(Boolean, default=False)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
class TelephonyRecord(Base):
    """Histórico de chamadas da planilha operacional diária."""

    __tablename__ = "telephony_records"
    __table_args__ = (
        UniqueConstraint(
            "row_hash",
            name="uq_telephony_records_row_hash",
        ),
        Index("ix_telephony_records_phone", "phone_normalized"),
        Index("ix_telephony_records_called_at", "called_at"),
        Index("ix_telephony_records_class", "operational_class"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    row_hash: Mapped[str] = mapped_column(String(64), unique=True)
    source_batch_id: Mapped[int] = mapped_column(
        ForeignKey("import_batches.id")
    )

    called_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    ddd: Mapped[str | None] = mapped_column(String(5), nullable=True)
    phone_raw: Mapped[str | None] = mapped_column(String(40), nullable=True)
    phone_normalized: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )

    status_raw: Mapped[str | None] = mapped_column(String(255), nullable=True)
    classification_filter: Mapped[str | None] = mapped_column(
        String(40), nullable=True
    )
    operational_class: Mapped[str] = mapped_column(
        String(20), default="OUTROS"
    )
    operational_class_original: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )
    depara_text: Mapped[str | None] = mapped_column(Text, nullable=True)

    call_duration_raw: Mapped[str | None] = mapped_column(
        String(40), nullable=True
    )
    call_duration_sec: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    call_started_raw: Mapped[str | None] = mapped_column(
        String(40), nullable=True
    )
    call_finished_raw: Mapped[str | None] = mapped_column(
        String(40), nullable=True
    )

    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )