CREATE TABLE IF NOT EXISTS mnt_equipements (
    equipment_id TEXT PRIMARY KEY,
    designation TEXT NOT NULL,
    famille TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mnt_droits (
    equipment_id TEXT NOT NULL REFERENCES mnt_equipements(equipment_id),
    groupe TEXT NOT NULL,
    PRIMARY KEY (equipment_id, groupe)
);
CREATE TABLE IF NOT EXISTS mnt_interventions (
    intervention_id TEXT PRIMARY KEY,
    equipment_id TEXT NOT NULL REFERENCES mnt_equipements(equipment_id),
    repere TEXT NOT NULL,
    date_intervention TEXT NOT NULL,
    code_alarme TEXT NOT NULL,
    resume TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mnt_tickets (
    ticket_id TEXT PRIMARY KEY,
    equipment_id TEXT NOT NULL REFERENCES mnt_equipements(equipment_id),
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    statut TEXT NOT NULL,
    cree_par TEXT NOT NULL,
    cree_le TEXT NOT NULL,
    cle_idempotence TEXT NOT NULL UNIQUE,
    empreinte TEXT NOT NULL
);
