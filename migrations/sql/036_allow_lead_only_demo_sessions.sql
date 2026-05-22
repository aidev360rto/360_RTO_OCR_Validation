-- Allow capturing email + terms leads before a demo file is uploaded.
ALTER TABLE demo_sessions
ALTER COLUMN trainer_guide_path DROP NOT NULL;
