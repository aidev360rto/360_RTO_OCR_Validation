from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Add storage for the automated AI rectification feature.

    Creates `auto_rectification_output` (one row per generated Word document,
    keyed via agent_execution_id like `rectification_plan_agent`) and adds
    `documents.source_docx_ref`, which records where the archived copy of the
    uploaded assessor guide lives so the document can be generated on demand
    after the uploads/ working copies have been cleaned up.

    Schema (matches database/models.py :: AutoRectificationOutput):
        id                 UUID  PK  DEFAULT uuid_generate_v4()
        agent_execution_id UUID  NOT NULL  REFERENCES agent_executions(id) ON DELETE CASCADE
        mode               VARCHAR NOT NULL  ('patch' | 'authored')
        patches_json       JSONB NOT NULL DEFAULT '{}'
        docx_s3_key        VARCHAR
        docx_local_path    VARCHAR
        docx_filename      VARCHAR
        source_docx_ref    VARCHAR
        applied_count      INTEGER NOT NULL DEFAULT 0
        skipped_count      INTEGER NOT NULL DEFAULT 0
        generation_report  JSONB
        created_at         TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
    """

    @property
    def migration_id(self) -> str:
        return '044_add_auto_rectification_output'

    @property
    def description(self) -> str:
        return 'Create auto_rectification_output table and documents.source_docx_ref column'

    def up(self, cursor) -> bool:
        """Create the table, its index and the documents column. Safe to re-run."""
        script = self.read_sql_file('044_add_auto_rectification_output.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        """Drop the table and remove the documents column."""
        cursor.execute("DROP TABLE IF EXISTS auto_rectification_output CASCADE;")
        cursor.execute("ALTER TABLE documents DROP COLUMN IF EXISTS source_docx_ref;")
        return True
