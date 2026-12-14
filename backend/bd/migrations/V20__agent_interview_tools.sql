-- V20: Register interview slots & booking agent tools (SA-76) and workflow state column (SA-76)
-- Dependent on V14__agent_tool_config.sql and V15__agent_conversation_state.sql.

ALTER TABLE agent_conversation_states
    ADD COLUMN IF NOT EXISTS workflow_json TEXT NOT NULL DEFAULT '{}';

INSERT INTO agent_tool_configs (
    tool_name, category, source_type, description,
    is_enabled, requires_auth, requires_confirmation, allowed_roles, max_calls_per_session
) VALUES
    (
        'interview_slots_list',
        'interview',
        'POSTGRES_INTERVIEWS',
        'Consulter les créneaux disponibles pour un entretien d''admission.',
        TRUE,
        TRUE,
        FALSE,
        'CANDIDAT,RESPONSABLE,ADMINISTRATEUR',
        30
    ),
    (
        'book_interview',
        'interview',
        'POSTGRES_INTERVIEWS',
        'Réserver et confirmer un créneau d''entretien candidat (opération avec modification de données).',
        TRUE,
        TRUE,
        TRUE,
        'CANDIDAT',
        5
    )
ON CONFLICT (tool_name) DO NOTHING;
