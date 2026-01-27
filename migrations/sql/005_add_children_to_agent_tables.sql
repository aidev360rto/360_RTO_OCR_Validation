
-- BEGIN;

-- ALTER TABLE knowledge_evidence_validation
-- ADD COLUMN children JSONB DEFAULT '[]'::jsonb;

-- CREATE INDEX idx_ke_validation_children_gin ON knowledge_evidence_validation USING GIN (children);

-- ALTER TABLE assessment_conditions_validation
-- ADD COLUMN children JSONB DEFAULT '[]'::jsonb;

-- CREATE INDEX idx_ac_validation_children_gin ON assessment_conditions_validation USING GIN (children);

-- COMMIT;
-- Add columnALTER TABLE knowledge_evidence_validationADD COLUMN IF NOT EXISTS children JSONB DEFAULT '{}'::jsonb;ALTER TABLE assessment_conditions_validationADD COLUMN IF NOT EXISTS children JSONB DEFAULT '{}'::jsonb;-- Create GIN index for JSONB queriesCREATE INDEX IF NOT EXISTS idx_kev_children_jsonbON knowledge_evidence_validationUSING GIN (children);CREATE INDEX IF NOT EXISTS idx_acv_children_jsonbON assessment_conditions_validationUSING GIN (children);
