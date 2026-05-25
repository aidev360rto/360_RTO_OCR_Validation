BEGIN;

ALTER TABLE knowledge_evidence_validation
ADD COLUMN IF NOT EXISTS children JSONB DEFAULT '{}'::jsonb;

ALTER TABLE assessment_conditions_validation
ADD COLUMN IF NOT EXISTS children JSONB DEFAULT '{}'::jsonb;

CREATE INDEX IF NOT EXISTS idx_kev_children_jsonb
ON knowledge_evidence_validation
USING GIN (children);

CREATE INDEX IF NOT EXISTS idx_acv_children_jsonb
ON assessment_conditions_validation
USING GIN (children);

COMMIT;
