-- V19: Enhance interview_slots for SA-75 availability slots, institution scope, and atomic booking guards.
-- Dependent on V2__users_and_applications.sql and V1__catalog.sql.

ALTER TABLE interview_slots
    ADD COLUMN IF NOT EXISTS institution_id INT NULL REFERENCES institutions (id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS booked_at TIMESTAMPTZ NULL;

-- Drop any existing status check constraint on interview_slots (name may vary if created inline in V2).
DO $$
DECLARE
    r RECORD;
BEGIN
    FOR r IN
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'interview_slots'::regclass
          AND contype = 'c'
          AND pg_get_constraintdef(oid) ILIKE '%status%'
    LOOP
        EXECUTE format('ALTER TABLE interview_slots DROP CONSTRAINT IF EXISTS %I', r.conname);
    END LOOP;
END $$;

ALTER TABLE interview_slots
    DROP CONSTRAINT IF EXISTS chk_interview_status;

ALTER TABLE interview_slots
    ADD CONSTRAINT chk_interview_status
    CHECK (status IN ('AVAILABLE', 'SCHEDULED', 'CONFIRMED', 'COMPLETED', 'CANCELLED', 'NO_SHOW'));

CREATE INDEX IF NOT EXISTS idx_interview_slots_institution_status
    ON interview_slots (institution_id, status, scheduled_at);

CREATE UNIQUE INDEX IF NOT EXISTS uq_interview_slots_interviewer_active_time
    ON interview_slots (interviewer_id, scheduled_at)
    WHERE status <> 'CANCELLED';
