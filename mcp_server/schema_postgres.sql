BEGIN;

ALTER TABLE mcp_tickets
    ADD COLUMN IF NOT EXISTS description TEXT NOT NULL DEFAULT '';
ALTER TABLE mcp_tickets
    ADD COLUMN IF NOT EXISTS idempotency_key TEXT;
ALTER TABLE mcp_tickets
    ADD COLUMN IF NOT EXISTS content_hash TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS uq_mcp_tickets_idempotency_key
    ON mcp_tickets (idempotency_key);

CREATE TABLE IF NOT EXISTS mcp_ticket_approvals (
    approval_id TEXT PRIMARY KEY,
    equipment_id TEXT NOT NULL REFERENCES mcp_equipment(equipment_id),
    intervention_id TEXT NOT NULL REFERENCES mcp_interventions(intervention_id),
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    approved_by_user_id TEXT NOT NULL REFERENCES mcp_users(user_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

COMMIT;
