-- Generated from data/mcp_seed.sql; do not edit by hand.
-- Seed MCP MaintiDoc entièrement fictif ; compatible SQLite.

-- Reproductible depuis data/universe.json et sa seed.

BEGIN;

CREATE TABLE IF NOT EXISTS mcp_groups (
    group_id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS mcp_users (
    user_id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    is_active INTEGER NOT NULL CHECK (is_active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS mcp_user_groups (
    user_id TEXT NOT NULL REFERENCES mcp_users(user_id),
    group_id TEXT NOT NULL REFERENCES mcp_groups(group_id),
    role TEXT NOT NULL,
    PRIMARY KEY (user_id, group_id)
);

CREATE TABLE IF NOT EXISTS mcp_group_permissions (
    group_id TEXT NOT NULL REFERENCES mcp_groups(group_id),
    equipment_family_id TEXT NOT NULL,
    can_read_history INTEGER NOT NULL CHECK (can_read_history IN (0, 1)),
    can_create_ticket INTEGER NOT NULL CHECK (can_create_ticket IN (0, 1)),
    can_approve_ticket INTEGER NOT NULL CHECK (can_approve_ticket IN (0, 1)),
    PRIMARY KEY (group_id, equipment_family_id)
);

CREATE TABLE IF NOT EXISTS mcp_equipment (
    equipment_id TEXT PRIMARY KEY,
    model_id TEXT NOT NULL,
    family_id TEXT NOT NULL,
    name TEXT NOT NULL,
    synthetic_serial TEXT NOT NULL UNIQUE,
    group_id TEXT NOT NULL REFERENCES mcp_groups(group_id)
);

CREATE TABLE IF NOT EXISTS mcp_interventions (
    intervention_id TEXT PRIMARY KEY,
    equipment_id TEXT NOT NULL REFERENCES mcp_equipment(equipment_id),
    occurred_at TEXT NOT NULL,
    alarm_code TEXT NOT NULL,
    summary TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('open', 'in_review', 'closed')),
    reported_by_user_id TEXT NOT NULL REFERENCES mcp_users(user_id)
);

CREATE TABLE IF NOT EXISTS mcp_tickets (
    ticket_id TEXT PRIMARY KEY,
    intervention_id TEXT NOT NULL UNIQUE REFERENCES mcp_interventions(intervention_id),
    title TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('draft', 'pending_approval', 'approved', 'rejected')
    ),
    created_by_user_id TEXT NOT NULL REFERENCES mcp_users(user_id),
    approved_by_user_id TEXT REFERENCES mcp_users(user_id),
    approval_note TEXT,
    created_at TEXT NOT NULL,
    CHECK (
        (status IN ('approved', 'rejected') AND approved_by_user_id IS NOT NULL)
        OR
        (status IN ('draft', 'pending_approval') AND approved_by_user_id IS NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_mcp_interventions_equipment_time ON mcp_interventions(equipment_id, occurred_at);

CREATE INDEX IF NOT EXISTS idx_mcp_tickets_status ON mcp_tickets(status);

INSERT INTO mcp_groups (group_id, name) VALUES
('GRP-PMP', 'Groupe fictif maintenance pompe'),
('GRP-CMP', 'Groupe fictif maintenance compresseur'),
('GRP-SUP', 'Groupe fictif supervision') ON CONFLICT DO NOTHING;

INSERT INTO mcp_users (user_id, username, display_name, is_active) VALUES
('USR-01', 'tech-pmp-a', 'Technicien fictif PMP A', 1),
('USR-02', 'tech-pmp-b', 'Technicien fictif PMP B', 1),
('USR-03', 'tech-cmp-a', 'Technicien fictif CMP A', 1),
('USR-04', 'tech-cmp-b', 'Technicien fictif CMP B', 1),
('USR-05', 'supervision-a', 'Superviseur fictif A', 1),
('USR-06', 'approbation-a', 'Approbateur fictif A', 1) ON CONFLICT DO NOTHING;

INSERT INTO mcp_user_groups (user_id, group_id, role) VALUES
('USR-01', 'GRP-PMP', 'technicien'),
('USR-02', 'GRP-PMP', 'technicien'),
('USR-03', 'GRP-CMP', 'technicien'),
('USR-04', 'GRP-CMP', 'technicien'),
('USR-05', 'GRP-SUP', 'superviseur'),
('USR-06', 'GRP-SUP', 'approbateur') ON CONFLICT DO NOTHING;

INSERT INTO mcp_group_permissions (group_id, equipment_family_id, can_read_history, can_create_ticket, can_approve_ticket) VALUES
('GRP-PMP', 'PMP', 1, 1, 0),
('GRP-PMP', 'CMP', 0, 0, 0),
('GRP-CMP', 'PMP', 0, 0, 0),
('GRP-CMP', 'CMP', 1, 1, 0),
('GRP-SUP', 'PMP', 1, 1, 1),
('GRP-SUP', 'CMP', 1, 1, 1) ON CONFLICT DO NOTHING;

INSERT INTO mcp_equipment (equipment_id, model_id, family_id, name, synthetic_serial, group_id) VALUES
('EQ-001', 'PMP-M01', 'PMP', 'Équipement fictif PMP 01', 'SYN-EQ-0001', 'GRP-PMP'),
('EQ-002', 'PMP-M02', 'PMP', 'Équipement fictif PMP 02', 'SYN-EQ-0002', 'GRP-PMP'),
('EQ-003', 'PMP-M01', 'PMP', 'Équipement fictif PMP 03', 'SYN-EQ-0003', 'GRP-PMP'),
('EQ-004', 'PMP-M02', 'PMP', 'Équipement fictif PMP 04', 'SYN-EQ-0004', 'GRP-PMP'),
('EQ-005', 'PMP-M01', 'PMP', 'Équipement fictif PMP 05', 'SYN-EQ-0005', 'GRP-PMP'),
('EQ-006', 'PMP-M02', 'PMP', 'Équipement fictif PMP 06', 'SYN-EQ-0006', 'GRP-PMP'),
('EQ-007', 'PMP-M01', 'PMP', 'Équipement fictif PMP 07', 'SYN-EQ-0007', 'GRP-PMP'),
('EQ-008', 'PMP-M02', 'PMP', 'Équipement fictif PMP 08', 'SYN-EQ-0008', 'GRP-PMP'),
('EQ-009', 'CMP-M01', 'CMP', 'Équipement fictif CMP 09', 'SYN-EQ-0009', 'GRP-CMP'),
('EQ-010', 'CMP-M02', 'CMP', 'Équipement fictif CMP 10', 'SYN-EQ-0010', 'GRP-CMP'),
('EQ-011', 'CMP-M01', 'CMP', 'Équipement fictif CMP 11', 'SYN-EQ-0011', 'GRP-CMP'),
('EQ-012', 'CMP-M02', 'CMP', 'Équipement fictif CMP 12', 'SYN-EQ-0012', 'GRP-CMP'),
('EQ-013', 'CMP-M01', 'CMP', 'Équipement fictif CMP 13', 'SYN-EQ-0013', 'GRP-CMP'),
('EQ-014', 'CMP-M02', 'CMP', 'Équipement fictif CMP 14', 'SYN-EQ-0014', 'GRP-CMP'),
('EQ-015', 'CMP-M01', 'CMP', 'Équipement fictif CMP 15', 'SYN-EQ-0015', 'GRP-CMP') ON CONFLICT DO NOTHING;

INSERT INTO mcp_interventions (intervention_id, equipment_id, occurred_at, alarm_code, summary, status, reported_by_user_id) VALUES
('INT-001', 'EQ-001', '2026-01-01T00:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-002', 'EQ-001', '2026-01-01T13:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-003', 'EQ-001', '2026-01-02T02:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-004', 'EQ-001', '2026-01-02T15:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-005', 'EQ-001', '2026-01-03T04:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-006', 'EQ-001', '2026-01-03T17:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-007', 'EQ-001', '2026-01-04T06:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-008', 'EQ-001', '2026-01-04T19:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-009', 'EQ-001', '2026-01-05T08:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-010', 'EQ-001', '2026-01-05T21:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-011', 'EQ-002', '2026-01-06T10:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-012', 'EQ-002', '2026-01-06T23:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-013', 'EQ-002', '2026-01-07T12:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-014', 'EQ-002', '2026-01-08T01:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-015', 'EQ-002', '2026-01-08T14:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-016', 'EQ-002', '2026-01-09T03:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-017', 'EQ-002', '2026-01-09T16:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-018', 'EQ-002', '2026-01-10T05:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-019', 'EQ-002', '2026-01-10T18:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-020', 'EQ-002', '2026-01-11T07:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-021', 'EQ-003', '2026-01-11T20:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-022', 'EQ-003', '2026-01-12T09:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-023', 'EQ-003', '2026-01-12T22:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-024', 'EQ-003', '2026-01-13T11:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-025', 'EQ-003', '2026-01-14T00:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-026', 'EQ-003', '2026-01-14T13:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-027', 'EQ-003', '2026-01-15T02:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-028', 'EQ-003', '2026-01-15T15:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-029', 'EQ-003', '2026-01-16T04:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-030', 'EQ-003', '2026-01-16T17:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-031', 'EQ-004', '2026-01-17T06:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-032', 'EQ-004', '2026-01-17T19:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-033', 'EQ-004', '2026-01-18T08:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-034', 'EQ-004', '2026-01-18T21:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-035', 'EQ-004', '2026-01-19T10:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-036', 'EQ-004', '2026-01-19T23:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-037', 'EQ-004', '2026-01-20T12:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-038', 'EQ-004', '2026-01-21T01:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-039', 'EQ-004', '2026-01-21T14:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-040', 'EQ-004', '2026-01-22T03:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-041', 'EQ-005', '2026-01-22T16:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-042', 'EQ-005', '2026-01-23T05:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-043', 'EQ-005', '2026-01-23T18:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-044', 'EQ-005', '2026-01-24T07:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-045', 'EQ-005', '2026-01-24T20:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-046', 'EQ-005', '2026-01-25T09:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-047', 'EQ-005', '2026-01-25T22:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-048', 'EQ-005', '2026-01-26T11:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-049', 'EQ-005', '2026-01-27T00:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-050', 'EQ-005', '2026-01-27T13:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-051', 'EQ-006', '2026-01-28T02:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-052', 'EQ-006', '2026-01-28T15:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-053', 'EQ-006', '2026-01-29T04:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-054', 'EQ-006', '2026-01-29T17:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-055', 'EQ-006', '2026-01-30T06:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-056', 'EQ-006', '2026-01-30T19:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-057', 'EQ-006', '2026-01-31T08:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-058', 'EQ-006', '2026-01-31T21:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-059', 'EQ-006', '2026-02-01T10:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-060', 'EQ-006', '2026-02-01T23:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-061', 'EQ-007', '2026-02-02T12:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-062', 'EQ-007', '2026-02-03T01:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-063', 'EQ-007', '2026-02-03T14:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-064', 'EQ-007', '2026-02-04T03:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-065', 'EQ-007', '2026-02-04T16:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-066', 'EQ-007', '2026-02-05T05:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-067', 'EQ-007', '2026-02-05T18:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-068', 'EQ-007', '2026-02-06T07:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-069', 'EQ-007', '2026-02-06T20:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-070', 'EQ-007', '2026-02-07T09:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-071', 'EQ-008', '2026-02-07T22:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-072', 'EQ-008', '2026-02-08T11:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-073', 'EQ-008', '2026-02-09T00:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-074', 'EQ-008', '2026-02-09T13:00:00+00:00', 'PMP-A02', 'Signalement documentaire fictif du code PMP-A02; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-075', 'EQ-008', '2026-02-10T02:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-076', 'EQ-008', '2026-02-10T15:00:00+00:00', 'PMP-A04', 'Signalement documentaire fictif du code PMP-A04; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-077', 'EQ-008', '2026-02-11T04:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-078', 'EQ-008', '2026-02-11T17:00:00+00:00', 'PMP-A03', 'Signalement documentaire fictif du code PMP-A03; aucune action réelle n''est décrite.', 'closed', 'USR-01'),
('INT-079', 'EQ-008', '2026-02-12T06:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'in_review', 'USR-01'),
('INT-080', 'EQ-008', '2026-02-12T19:00:00+00:00', 'PMP-A01', 'Signalement documentaire fictif du code PMP-A01; aucune action réelle n''est décrite.', 'open', 'USR-01'),
('INT-081', 'EQ-009', '2026-02-13T08:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-082', 'EQ-009', '2026-02-13T21:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-083', 'EQ-009', '2026-02-14T10:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-084', 'EQ-009', '2026-02-14T23:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-085', 'EQ-009', '2026-02-15T12:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-086', 'EQ-009', '2026-02-16T01:00:00+00:00', 'CMP-A03', 'Signalement documentaire fictif du code CMP-A03; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-087', 'EQ-009', '2026-02-16T14:00:00+00:00', 'CMP-A03', 'Signalement documentaire fictif du code CMP-A03; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-088', 'EQ-009', '2026-02-17T03:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-089', 'EQ-009', '2026-02-17T16:00:00+00:00', 'CMP-A03', 'Signalement documentaire fictif du code CMP-A03; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-090', 'EQ-009', '2026-02-18T05:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-091', 'EQ-010', '2026-02-18T18:00:00+00:00', 'CMP-A03', 'Signalement documentaire fictif du code CMP-A03; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-092', 'EQ-010', '2026-02-19T07:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-093', 'EQ-010', '2026-02-19T20:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-094', 'EQ-010', '2026-02-20T09:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-095', 'EQ-010', '2026-02-20T22:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-096', 'EQ-010', '2026-02-21T11:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-097', 'EQ-010', '2026-02-22T00:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-098', 'EQ-010', '2026-02-22T13:00:00+00:00', 'CMP-A03', 'Signalement documentaire fictif du code CMP-A03; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-099', 'EQ-010', '2026-02-23T02:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-100', 'EQ-010', '2026-02-23T15:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-101', 'EQ-011', '2026-02-24T04:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-102', 'EQ-011', '2026-02-24T17:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-103', 'EQ-011', '2026-02-25T06:00:00+00:00', 'CMP-A03', 'Signalement documentaire fictif du code CMP-A03; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-104', 'EQ-011', '2026-02-25T19:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-105', 'EQ-011', '2026-02-26T08:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-106', 'EQ-011', '2026-02-26T21:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-107', 'EQ-011', '2026-02-27T10:00:00+00:00', 'CMP-A03', 'Signalement documentaire fictif du code CMP-A03; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-108', 'EQ-011', '2026-02-27T23:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-109', 'EQ-011', '2026-02-28T12:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-110', 'EQ-011', '2026-03-01T01:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-111', 'EQ-012', '2026-03-01T14:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-112', 'EQ-012', '2026-03-02T03:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-113', 'EQ-012', '2026-03-02T16:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-114', 'EQ-012', '2026-03-03T05:00:00+00:00', 'CMP-A03', 'Signalement documentaire fictif du code CMP-A03; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-115', 'EQ-012', '2026-03-03T18:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-116', 'EQ-012', '2026-03-04T07:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-117', 'EQ-012', '2026-03-04T20:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-118', 'EQ-012', '2026-03-05T09:00:00+00:00', 'CMP-A03', 'Signalement documentaire fictif du code CMP-A03; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-119', 'EQ-012', '2026-03-05T22:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-120', 'EQ-012', '2026-03-06T11:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-121', 'EQ-013', '2026-03-07T00:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-122', 'EQ-013', '2026-03-07T13:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-123', 'EQ-013', '2026-03-08T02:00:00+00:00', 'CMP-A03', 'Signalement documentaire fictif du code CMP-A03; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-124', 'EQ-013', '2026-03-08T15:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-125', 'EQ-013', '2026-03-09T04:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-126', 'EQ-013', '2026-03-09T17:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-127', 'EQ-013', '2026-03-10T06:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-128', 'EQ-013', '2026-03-10T19:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-129', 'EQ-013', '2026-03-11T08:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-130', 'EQ-013', '2026-03-11T21:00:00+00:00', 'CMP-A03', 'Signalement documentaire fictif du code CMP-A03; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-131', 'EQ-014', '2026-03-12T10:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-132', 'EQ-014', '2026-03-12T23:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-133', 'EQ-014', '2026-03-13T12:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-134', 'EQ-014', '2026-03-14T01:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-135', 'EQ-014', '2026-03-14T14:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-136', 'EQ-014', '2026-03-15T03:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-137', 'EQ-014', '2026-03-15T16:00:00+00:00', 'CMP-A03', 'Signalement documentaire fictif du code CMP-A03; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-138', 'EQ-014', '2026-03-16T05:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-139', 'EQ-014', '2026-03-16T18:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-140', 'EQ-014', '2026-03-17T07:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-141', 'EQ-015', '2026-03-17T20:00:00+00:00', 'CMP-A02', 'Signalement documentaire fictif du code CMP-A02; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-142', 'EQ-015', '2026-03-18T09:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-143', 'EQ-015', '2026-03-18T22:00:00+00:00', 'CMP-A03', 'Signalement documentaire fictif du code CMP-A03; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-144', 'EQ-015', '2026-03-19T11:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-145', 'EQ-015', '2026-03-20T00:00:00+00:00', 'CMP-A03', 'Signalement documentaire fictif du code CMP-A03; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-146', 'EQ-015', '2026-03-20T13:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-147', 'EQ-015', '2026-03-21T02:00:00+00:00', 'CMP-A01', 'Signalement documentaire fictif du code CMP-A01; aucune action réelle n''est décrite.', 'closed', 'USR-03'),
('INT-148', 'EQ-015', '2026-03-21T15:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'in_review', 'USR-03'),
('INT-149', 'EQ-015', '2026-03-22T04:00:00+00:00', 'CMP-A04', 'Signalement documentaire fictif du code CMP-A04; aucune action réelle n''est décrite.', 'open', 'USR-03'),
('INT-150', 'EQ-015', '2026-03-22T17:00:00+00:00', 'CMP-A03', 'Signalement documentaire fictif du code CMP-A03; aucune action réelle n''est décrite.', 'closed', 'USR-03') ON CONFLICT DO NOTHING;

INSERT INTO mcp_tickets (ticket_id, intervention_id, title, status, created_by_user_id, approved_by_user_id, approval_note, created_at) VALUES
('TKT-001', 'INT-001', 'Ticket documentaire fictif 01', 'draft', 'USR-01', NULL, NULL, '2026-01-02T00:00:00+00:00'),
('TKT-002', 'INT-004', 'Ticket documentaire fictif 02', 'pending_approval', 'USR-01', NULL, NULL, '2026-01-03T00:00:00+00:00'),
('TKT-003', 'INT-007', 'Ticket documentaire fictif 03', 'approved', 'USR-01', 'USR-06', 'Décision fictive de démonstration.', '2026-01-04T00:00:00+00:00'),
('TKT-004', 'INT-010', 'Ticket documentaire fictif 04', 'rejected', 'USR-01', 'USR-06', 'Décision fictive de démonstration.', '2026-01-05T00:00:00+00:00'),
('TKT-005', 'INT-013', 'Ticket documentaire fictif 05', 'draft', 'USR-01', NULL, NULL, '2026-01-06T00:00:00+00:00'),
('TKT-006', 'INT-016', 'Ticket documentaire fictif 06', 'pending_approval', 'USR-01', NULL, NULL, '2026-01-07T00:00:00+00:00'),
('TKT-007', 'INT-019', 'Ticket documentaire fictif 07', 'approved', 'USR-01', 'USR-06', 'Décision fictive de démonstration.', '2026-01-08T00:00:00+00:00'),
('TKT-008', 'INT-022', 'Ticket documentaire fictif 08', 'rejected', 'USR-01', 'USR-06', 'Décision fictive de démonstration.', '2026-01-09T00:00:00+00:00'),
('TKT-009', 'INT-025', 'Ticket documentaire fictif 09', 'draft', 'USR-01', NULL, NULL, '2026-01-10T00:00:00+00:00'),
('TKT-010', 'INT-028', 'Ticket documentaire fictif 10', 'pending_approval', 'USR-01', NULL, NULL, '2026-01-11T00:00:00+00:00'),
('TKT-011', 'INT-031', 'Ticket documentaire fictif 11', 'approved', 'USR-01', 'USR-06', 'Décision fictive de démonstration.', '2026-01-12T00:00:00+00:00'),
('TKT-012', 'INT-034', 'Ticket documentaire fictif 12', 'rejected', 'USR-01', 'USR-06', 'Décision fictive de démonstration.', '2026-01-13T00:00:00+00:00'),
('TKT-013', 'INT-037', 'Ticket documentaire fictif 13', 'draft', 'USR-01', NULL, NULL, '2026-01-14T00:00:00+00:00'),
('TKT-014', 'INT-040', 'Ticket documentaire fictif 14', 'pending_approval', 'USR-01', NULL, NULL, '2026-01-15T00:00:00+00:00'),
('TKT-015', 'INT-043', 'Ticket documentaire fictif 15', 'approved', 'USR-01', 'USR-06', 'Décision fictive de démonstration.', '2026-01-16T00:00:00+00:00'),
('TKT-016', 'INT-046', 'Ticket documentaire fictif 16', 'rejected', 'USR-01', 'USR-06', 'Décision fictive de démonstration.', '2026-01-17T00:00:00+00:00'),
('TKT-017', 'INT-049', 'Ticket documentaire fictif 17', 'draft', 'USR-01', NULL, NULL, '2026-01-18T00:00:00+00:00'),
('TKT-018', 'INT-052', 'Ticket documentaire fictif 18', 'pending_approval', 'USR-01', NULL, NULL, '2026-01-19T00:00:00+00:00'),
('TKT-019', 'INT-055', 'Ticket documentaire fictif 19', 'approved', 'USR-01', 'USR-06', 'Décision fictive de démonstration.', '2026-01-20T00:00:00+00:00'),
('TKT-020', 'INT-058', 'Ticket documentaire fictif 20', 'rejected', 'USR-01', 'USR-06', 'Décision fictive de démonstration.', '2026-01-21T00:00:00+00:00'),
('TKT-021', 'INT-061', 'Ticket documentaire fictif 21', 'draft', 'USR-01', NULL, NULL, '2026-01-22T00:00:00+00:00'),
('TKT-022', 'INT-064', 'Ticket documentaire fictif 22', 'pending_approval', 'USR-01', NULL, NULL, '2026-01-23T00:00:00+00:00'),
('TKT-023', 'INT-067', 'Ticket documentaire fictif 23', 'approved', 'USR-01', 'USR-06', 'Décision fictive de démonstration.', '2026-01-24T00:00:00+00:00'),
('TKT-024', 'INT-070', 'Ticket documentaire fictif 24', 'rejected', 'USR-01', 'USR-06', 'Décision fictive de démonstration.', '2026-01-25T00:00:00+00:00'),
('TKT-025', 'INT-073', 'Ticket documentaire fictif 25', 'draft', 'USR-01', NULL, NULL, '2026-01-26T00:00:00+00:00'),
('TKT-026', 'INT-076', 'Ticket documentaire fictif 26', 'pending_approval', 'USR-01', NULL, NULL, '2026-01-27T00:00:00+00:00'),
('TKT-027', 'INT-079', 'Ticket documentaire fictif 27', 'approved', 'USR-01', 'USR-06', 'Décision fictive de démonstration.', '2026-01-28T00:00:00+00:00'),
('TKT-028', 'INT-082', 'Ticket documentaire fictif 28', 'rejected', 'USR-03', 'USR-06', 'Décision fictive de démonstration.', '2026-01-29T00:00:00+00:00'),
('TKT-029', 'INT-085', 'Ticket documentaire fictif 29', 'draft', 'USR-03', NULL, NULL, '2026-01-30T00:00:00+00:00'),
('TKT-030', 'INT-088', 'Ticket documentaire fictif 30', 'pending_approval', 'USR-03', NULL, NULL, '2026-01-31T00:00:00+00:00'),
('TKT-031', 'INT-091', 'Ticket documentaire fictif 31', 'approved', 'USR-03', 'USR-06', 'Décision fictive de démonstration.', '2026-02-01T00:00:00+00:00'),
('TKT-032', 'INT-094', 'Ticket documentaire fictif 32', 'rejected', 'USR-03', 'USR-06', 'Décision fictive de démonstration.', '2026-02-02T00:00:00+00:00'),
('TKT-033', 'INT-097', 'Ticket documentaire fictif 33', 'draft', 'USR-03', NULL, NULL, '2026-02-03T00:00:00+00:00'),
('TKT-034', 'INT-100', 'Ticket documentaire fictif 34', 'pending_approval', 'USR-03', NULL, NULL, '2026-02-04T00:00:00+00:00'),
('TKT-035', 'INT-103', 'Ticket documentaire fictif 35', 'approved', 'USR-03', 'USR-06', 'Décision fictive de démonstration.', '2026-02-05T00:00:00+00:00'),
('TKT-036', 'INT-106', 'Ticket documentaire fictif 36', 'rejected', 'USR-03', 'USR-06', 'Décision fictive de démonstration.', '2026-02-06T00:00:00+00:00'),
('TKT-037', 'INT-109', 'Ticket documentaire fictif 37', 'draft', 'USR-03', NULL, NULL, '2026-02-07T00:00:00+00:00'),
('TKT-038', 'INT-112', 'Ticket documentaire fictif 38', 'pending_approval', 'USR-03', NULL, NULL, '2026-02-08T00:00:00+00:00'),
('TKT-039', 'INT-115', 'Ticket documentaire fictif 39', 'approved', 'USR-03', 'USR-06', 'Décision fictive de démonstration.', '2026-02-09T00:00:00+00:00'),
('TKT-040', 'INT-118', 'Ticket documentaire fictif 40', 'rejected', 'USR-03', 'USR-06', 'Décision fictive de démonstration.', '2026-02-10T00:00:00+00:00') ON CONFLICT DO NOTHING;

COMMIT;

-- Comptages de contrôle : groupes, utilisateurs, équipements, interventions, tickets.

SELECT 'mcp_groups' AS table_name, COUNT(*) AS row_count FROM mcp_groups;

SELECT 'mcp_users' AS table_name, COUNT(*) AS row_count FROM mcp_users;

SELECT 'mcp_equipment' AS table_name, COUNT(*) AS row_count FROM mcp_equipment;

SELECT 'mcp_interventions' AS table_name, COUNT(*) AS row_count FROM mcp_interventions;

SELECT 'mcp_tickets' AS table_name, COUNT(*) AS row_count FROM mcp_tickets;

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
