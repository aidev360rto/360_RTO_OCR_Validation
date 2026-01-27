
BEGIN;

ALTER TABLE knowledge_evidence_validation
ADD COLUMN children JSONB DEFAULT '[]'::jsonb;

CREATE INDEX idx_ke_validation_children_gin ON knowledge_evidence_validation USING GIN (children);

ALTER TABLE assessment_conditions_validation
ADD COLUMN children JSONB DEFAULT '[]'::jsonb;

CREATE INDEX idx_ac_validation_children_gin ON assessment_conditions_validation USING GIN (children);

COMMIT;
