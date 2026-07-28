from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Create the rectification_plan_agent table.

    This table stores the JSON output produced by the rectification_plan_agent
    for each processing run.  It is keyed via agent_execution_id (FK to
    agent_executions) so the plan can be retrieved without re-running the agent,
    satisfying the idempotency requirement in app.py's rectification_plan route.

    Schema (matches database/models.py :: RectificationPlanAgent):
        id                 UUID  PK  DEFAULT uuid_generate_v4()
        agent_execution_id UUID  NOT NULL  REFERENCES agent_executions(id) ON DELETE CASCADE
        plan_data          JSONB NOT NULL  DEFAULT '{}'
        created_at         TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP

    Indexes:
        - idx_rectification_plan_agent_execution  (btree, agent_execution_id)
        - idx_rectification_plan_agent_plan_data_gin (GIN, plan_data)
    """

    @property
    def migration_id(self) -> str:
        return '043_add_rectification_plan_agent_table'

    @property
    def description(self) -> str:
        return 'Create rectification_plan_agent table to persist rectification plan output'

    def up(self, cursor) -> bool:
        """
        Execute the migration (apply changes).
        Creates the rectification_plan_agent table and its indexes.
        Uses IF NOT EXISTS so re-running is safe.
        """
        script = self.read_sql_file('043_add_rectification_plan_agent_table.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        """
        Rollback the migration (revert changes).
        Drops the table and its dependent indexes (CASCADE).
        """
        cursor.execute(
            "DROP TABLE IF EXISTS rectification_plan_agent CASCADE;"
        )
        return True
