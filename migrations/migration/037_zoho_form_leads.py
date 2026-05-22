"""
Migration: 037_zoho_form_leads
Description: Create zoho_form_leads table to persist Zoho Forms webhook submissions
             before syncing to Zoho CRM. Makes the app the single source of truth for leads.
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Creates the zoho_form_leads table.

    This table stores every lead submitted via Zoho Forms webhooks:
    - Full identity + UTM attribution fields
    - Raw JSON payload for audit / replay
    - CRM sync tracking (crm_synced, crm_record_id, crm_contact_id)
    """

    @property
    def migration_id(self) -> str:
        return '037_zoho_form_leads'

    @property
    def description(self) -> str:
        return "Create zoho_form_leads table for Zoho Forms webhook receiver"

    def up(self, cursor) -> bool:
        script = self.read_sql_file('037_zoho_form_leads.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        cursor.execute("DROP TABLE IF EXISTS zoho_form_leads CASCADE;")
        return True
