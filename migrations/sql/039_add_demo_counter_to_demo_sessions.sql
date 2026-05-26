-- Migration: 039_add_demo_counter_to_demo_sessions.sql
-- Add a persisted per-session demo counter so the email demo limit can be adjusted later.

ALTER TABLE demo_sessions
    ADD COLUMN IF NOT EXISTS demo_counter INTEGER NOT NULL DEFAULT 0;

WITH ranked_demo_sessions AS (
    SELECT
        id,
        ROW_NUMBER() OVER (
            PARTITION BY LOWER(email)
            ORDER BY created_at ASC, id ASC
        ) AS counter_value
    FROM demo_sessions
    WHERE email IS NOT NULL
      AND is_demo IS TRUE
      AND (
          (trainer_guide_path IS NOT NULL AND trainer_guide_path <> '')
          OR status IN (
              'demo_processing',
              'demo_done',
              'upgraded',
              'full_processing',
              'completed',
              'converted'
          )
      )
)
UPDATE demo_sessions AS ds
SET demo_counter = ranked_demo_sessions.counter_value
FROM ranked_demo_sessions
WHERE ds.id = ranked_demo_sessions.id;

CREATE INDEX IF NOT EXISTS idx_demo_sessions_email_demo_counter
    ON demo_sessions (LOWER(email), demo_counter);
