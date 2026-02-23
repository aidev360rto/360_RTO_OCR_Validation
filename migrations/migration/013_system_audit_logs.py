"""
Migration: 013_system_audit_logs
Description: Create system_audit_logs table for tracking system activities

This table tracks:
- User login/logout
- File uploads/deletions
- Admin actions (create/update/delete users)
- Role/permission changes
- Credit or billing updates

Expected Fields:
- user_id: The user who performed the action
- action_type: Type of action (LOGIN, LOGOUT, CREATE, UPDATE, DELETE, etc.)
- module_name: Module where action occurred (AUTH, USERS, DOCUMENTS, CREDITS, etc.)
- description: Detailed description of the action
- ip_address: IP address of the user
- user_agent: Browser/User-Agent string
- created_at: Timestamp of the action
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Create System Audit Logs Table
    """
    
    @property
    def migration_id(self) -> str:
        return '013_system_audit_logs'
    
    @property
    def migration_id(self) -> str:
        return '013_system_audit_logs'
    
    @property
    def description(self) -> str:
        return 'Create system audit logs table for tracking system activities'
    
    def up(self, cursor) -> bool:
        """
        Execute the migration (apply changes)
        Similar to TypeORM's: await queryRunner.query(script)
        """
        # Read the SQL file (similar to fs.readFileSync)
        script = self.read_sql_file('013_system_audit_logs.sql')
        
        # Execute the SQL script (similar to queryRunner.query(script))
        self.query(cursor, script)
        
        return True
