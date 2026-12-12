-- V14: Agent tool & source configuration (SA-67) + pending action confirmations (SA-63)

CREATE TABLE IF NOT EXISTS agent_tool_configs (
    id SERIAL PRIMARY KEY,
    tool_name VARCHAR(64) NOT NULL UNIQUE,
    category VARCHAR(32) NOT NULL,
    source_type VARCHAR(32) NULL,
    description TEXT NOT NULL,
    is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    requires_auth BOOLEAN NOT NULL DEFAULT FALSE,
    requires_confirmation BOOLEAN NOT NULL DEFAULT FALSE,
    allowed_roles TEXT NOT NULL DEFAULT 'INVITE,CANDIDAT,RESPONSABLE,ADMINISTRATEUR',
    max_calls_per_session INTEGER NOT NULL DEFAULT 20,
    updated_by UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO agent_tool_configs (
    tool_name, category, source_type, description,
    is_enabled, requires_auth, requires_confirmation, allowed_roles, max_calls_per_session
) VALUES
    ('catalog_programs', 'catalog', 'POSTGRES_CATALOG', 'Consulter la liste et les détails des formations publiées.', TRUE, FALSE, FALSE, 'INVITE,CANDIDAT,RESPONSABLE,ADMINISTRATEUR', 30),
    ('catalog_fees', 'catalog', 'POSTGRES_CATALOG', 'Consulter les tarifs officiels et promotions des formations.', TRUE, FALSE, FALSE, 'INVITE,CANDIDAT,RESPONSABLE,ADMINISTRATEUR', 30),
    ('catalog_conditions', 'catalog', 'POSTGRES_CATALOG', 'Consulter les conditions d''admission et prérequis des formations.', TRUE, FALSE, FALSE, 'INVITE,CANDIDAT,RESPONSABLE,ADMINISTRATEUR', 30),
    ('catalog_deadlines', 'catalog', 'POSTGRES_CATALOG', 'Consulter les dates limites et sessions d''admission.', TRUE, FALSE, FALSE, 'INVITE,CANDIDAT,RESPONSABLE,ADMINISTRATEUR', 30),
    ('rag_answer', 'rag', 'RAG_CORPUS', 'Interroger les documents officiels (règlements, brochures) via RAG.', TRUE, FALSE, FALSE, 'INVITE,CANDIDAT,RESPONSABLE,ADMINISTRATEUR', 25),
    ('orientation_recommend', 'orientation', 'QCM_ML', 'Analyser le profil du candidat et recommander des formations adaptées.', TRUE, FALSE, FALSE, 'INVITE,CANDIDAT,RESPONSABLE,ADMINISTRATEUR', 20),
    ('pre_register', 'application', 'POSTGRES_APPLICATIONS', 'Créer une préinscription candidat (opération avec modification de données).', TRUE, TRUE, TRUE, 'CANDIDAT', 5)
ON CONFLICT (tool_name) DO NOTHING;

CREATE TABLE IF NOT EXISTS agent_pending_confirmations (
    token VARCHAR(64) PRIMARY KEY,
    session_key VARCHAR(128) NOT NULL,
    user_id UUID NULL REFERENCES users(id) ON DELETE CASCADE,
    tool_name VARCHAR(64) NOT NULL,
    payload_json TEXT NOT NULL,
    summary TEXT NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_agent_confirmations_session ON agent_pending_confirmations (session_key, status);
