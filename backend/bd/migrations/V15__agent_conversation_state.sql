-- V15: Agent conversation memory (SA-66) — partial candidate profile kept between turns

CREATE TABLE IF NOT EXISTS agent_conversation_states (
    session_key VARCHAR(128) PRIMARY KEY,
    profile_json TEXT NOT NULL DEFAULT '{}',
    awaiting VARCHAR(32) NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_agent_conversation_states_updated ON agent_conversation_states (updated_at);
