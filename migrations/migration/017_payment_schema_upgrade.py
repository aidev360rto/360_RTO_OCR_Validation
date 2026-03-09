"""
Migration: 017_payment_schema_upgrade
Description: Production-grade payment schema upgrade.
  - Fix critical bug: drop unique constraint on payment_events.stripe_session_id
  - Add event_type, raw_event_snapshot, processing_duration_ms to payment_events
  - Add failure_reason, refund_amount, refunded_at to payment_logs
  - Add 8 new columns + composite indexes to payment_transactions
  - Create payment_refunds table
  - Create payment_webhooks_raw table
"""
from .base import MigrationInterface


class Migration(MigrationInterface):

    @property
    def migration_id(self) -> str:
        return "017_payment_schema_upgrade"

    @property
    def description(self) -> str:
        return "Production-grade payment schema upgrade: fix PaymentEvent unique bug, add scale columns/indexes, PaymentRefund + PaymentWebhookRaw tables"

    def up(self, cursor) -> bool:
        script = self.read_sql_file("017_payment_schema_upgrade.sql")
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        """
        Rollback: removes new tables and columns added in this migration.
        Cannot restore the unique constraint on stripe_session_id (intentionally dropped).
        """
        # Drop new tables
        cursor.execute("DROP TABLE IF EXISTS payment_webhooks_raw;")
        cursor.execute("DROP TABLE IF EXISTS payment_refunds;")

        # Drop new columns from payment_events
        cursor.execute("ALTER TABLE payment_events DROP COLUMN IF EXISTS event_type;")
        cursor.execute("ALTER TABLE payment_events DROP COLUMN IF EXISTS raw_event_snapshot;")
        cursor.execute("ALTER TABLE payment_events DROP COLUMN IF EXISTS processing_duration_ms;")

        # Drop new columns from payment_logs
        cursor.execute("ALTER TABLE payment_logs DROP COLUMN IF EXISTS failure_reason;")
        cursor.execute("ALTER TABLE payment_logs DROP COLUMN IF EXISTS refund_amount;")
        cursor.execute("ALTER TABLE payment_logs DROP COLUMN IF EXISTS refunded_at;")

        # Drop new columns from payment_transactions
        for col in [
            "attempt_number", "superseded_by", "stripe_customer_id",
            "checkout_session_url", "stripe_payment_method_type",
            "ip_address", "completed_at", "expires_at",
        ]:
            cursor.execute(f"ALTER TABLE payment_transactions DROP COLUMN IF EXISTS {col};")

        # Drop composite indexes
        for idx in [
            "ix_pt_user_status", "ix_pt_user_created", "ix_pt_ip_created",
            "ix_pt_expires_status", "ix_pl_stripe_session", "ix_pl_user_created",
            "ix_pe_stripe_session_id", "ix_pe_session_type",
            "ix_pwr_stripe_event_id", "ix_pwr_received_status",
        ]:
            cursor.execute(f"DROP INDEX IF EXISTS {idx};")

        return True
