-- Migration: 044_add_auto_rectification_output
-- Description: Support for the automated AI rectification feature, which rewrites the
--              RTO's uploaded assessor guide into a compliant, marked-up Word document.
--
-- Two changes:
--   1. documents.source_docx_ref  - archived location of the source assessor guide.
--      uploads/ copies are deleted once the validation pipeline finishes, but the
--      rectified document is generated on demand from the Rectification Plan page
--      long after that. This column records where the archived original lives:
--        's3://<object key>'   when S3 is configured
--        'file://<path>'       local fallback
--   2. auto_rectification_output - one row per generated document, keyed via
--      agent_execution_id in the same way as rectification_plan_agent, so a
--      repeat download serves the cached file instead of re-running the model.

ALTER TABLE documents
    ADD COLUMN IF NOT EXISTS source_docx_ref VARCHAR;

CREATE TABLE IF NOT EXISTS auto_rectification_output (
    id                  UUID        PRIMARY KEY DEFAULT uuid_generate_v4(),
    agent_execution_id  UUID        NOT NULL REFERENCES agent_executions(id) ON DELETE CASCADE,
    mode                VARCHAR     NOT NULL,
    patches_json        JSONB       NOT NULL DEFAULT '{}'::jsonb,
    docx_s3_key         VARCHAR,
    docx_local_path     VARCHAR,
    docx_filename       VARCHAR,
    source_docx_ref     VARCHAR,
    applied_count       INTEGER     NOT NULL DEFAULT 0,
    skipped_count       INTEGER     NOT NULL DEFAULT 0,
    generation_report   JSONB,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_auto_rectification_output_execution UNIQUE (agent_execution_id),
    CONSTRAINT ck_auto_rectification_output_mode CHECK (mode IN ('patch', 'authored'))
);

CREATE INDEX IF NOT EXISTS idx_auto_rectification_output_execution
    ON auto_rectification_output (agent_execution_id);
