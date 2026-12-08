-- V13: Idempotent FK from quiz_submissions(session_id) to chat_sessions(id)
-- Runs safely after V10__chat_sessions.sql, compatible with both fresh DBs and DBs migrated earlier.

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint c
        JOIN pg_attribute a
          ON a.attrelid = c.conrelid
         AND a.attnum = ANY (c.conkey)
        WHERE c.conrelid = 'quiz_submissions'::regclass
          AND c.contype = 'f'
          AND a.attname = 'session_id'
    ) THEN
        ALTER TABLE quiz_submissions
            ADD CONSTRAINT fk_quiz_submissions_session_id
            FOREIGN KEY (session_id) REFERENCES chat_sessions (id) ON DELETE SET NULL;
    END IF;
END $$;
