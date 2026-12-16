-- Referência conceitual. O SQLAlchemy cria o esquema inicial em desenvolvimento.
-- Produção: use Alembic migrations, revisão de índices, privilégios mínimos e backup.
CREATE INDEX IF NOT EXISTS ix_contacts_location_status ON contacts(location_status);
CREATE INDEX IF NOT EXISTS ix_contacts_created_at ON contacts(created_at);
CREATE INDEX IF NOT EXISTS ix_call_attempts_outcome_date ON call_attempts(outcome, attempted_at);
CREATE INDEX IF NOT EXISTS ix_audit_logs_created_at ON audit_logs(created_at);
