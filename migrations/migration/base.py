"""
Base Migration Class
All migration files should inherit from this class (similar to TypeORM's MigrationInterface)
"""
import os
from pathlib import Path
from abc import ABC, abstractmethod
from typing import List, Optional


class MigrationInterface(ABC):
    """
    Interface for database migrations (similar to TypeORM's MigrationInterface)

    Each migration should:
    1. Define a unique migration_id (e.g., '001_create_users_table' or 'DbStructure201736741590152')
    2. Implement the up() method to run SQL files
    3. Optionally implement down() method for rollback
    """

    def __init__(self):
        """Initialize the migration"""
        migrations_dir = Path(__file__).parent.parent
        self.sql_dir = migrations_dir / 'sql'
        self.migration_dir = migrations_dir / 'migration'

    @property
    @abstractmethod
    def migration_id(self) -> str:
        """
        Unique identifier for this migration.
        Should match the pattern: NNN_description (e.g., '001_create_users_table')
        """
        pass

    @property
    @abstractmethod
    def description(self) -> str:
        """Human-readable description of what this migration does"""
        pass

    def get_sql_file(self, filename: str) -> Path:
        """
        Get the path to a SQL file in the sql directory

        Args:
            filename: Name of the SQL file (e.g., '001_create_users_table.sql')

        Returns:
            Path object to the SQL file
        """
        sql_path = self.sql_dir / filename
        if not sql_path.exists():
            raise FileNotFoundError(f"SQL file not found: {sql_path}")
        return sql_path

    def read_sql_file(self, filename: str) -> str:
        """
        Read the contents of a SQL file

        Args:
            filename: Name of the SQL file

        Returns:
            Contents of the SQL file as a string
        """
        sql_path = self.get_sql_file(filename)
        with open(sql_path, 'r', encoding='utf-8') as f:
            return f.read()

    def get_sql_statements(self, filename: str) -> List[str]:
        """
        Parse a SQL file and return individual statements

        Args:
            filename: Name of the SQL file

        Returns:
            List of SQL statements
        """
        content = self.read_sql_file(filename)
        return self._parse_sql_statements(content)

    @abstractmethod
    def up(self, cursor) -> bool:
        """
        Execute the migration (apply changes).
        This method should execute SQL statements from SQL files.

        Args:
            cursor: Database cursor to execute SQL

        Returns:
            True if migration succeeded, False otherwise
        """
        pass

    def down(self, cursor) -> bool:
        """
        Rollback the migration (revert changes).
        Optional - implement if you need rollback functionality.

        Args:
            cursor: Database cursor to execute SQL

        Returns:
            True if rollback succeeded, False otherwise
        """
        return True

    def query(self, cursor, sql: str):
        """
        Execute a SQL query (similar to TypeORM's queryRunner.query())
        This method executes the SQL script as-is, handling multiple statements

        Args:
            cursor: Database cursor
            sql: SQL script to execute (can contain multiple statements)
        """
        statements = self._parse_sql_statements(sql)
        for statement in statements:
            if statement.strip():
                cursor.execute(statement)

    def _parse_sql_statements(self, sql: str) -> List[str]:
        """
        Parse SQL string into individual statements
        Handles strings, comments, dollar-quoted strings, and semicolons properly
        """
        lines = []
        for line in sql.split('\n'):
            if '--' in line:
                comment_pos = line.find('--')
                before_comment = line[:comment_pos]
                single_quotes = before_comment.count("'") - before_comment.count("\\'")
                double_quotes = before_comment.count('"') - before_comment.count('\\"')
                if single_quotes % 2 == 0 and double_quotes % 2 == 0:
                    line = line[:comment_pos].rstrip()
            if line.strip():
                lines.append(line)

        content = '\n'.join(lines)

        statements = []
        current_stmt = []
        in_single_quote = False
        in_double_quote = False
        in_dollar_quote = False
        dollar_tag = None
        i = 0

        while i < len(content):
            char = content[i]
            next_char = content[i + 1] if i + 1 < len(content) else None
            char_after_next = content[i + 2] if i + 2 < len(content) else None

            if char == '\\' and next_char and not in_dollar_quote:
                current_stmt.append(char + next_char)
                i += 2
                continue

            if char == '$' and not in_single_quote and not in_double_quote:
                if not in_dollar_quote:
                    tag_start = i + 1
                    tag_end = tag_start
                    while tag_end < len(content) and content[tag_end] != '$':
                        tag_end += 1
                    if tag_end < len(content):
                        dollar_tag = content[tag_start:tag_end]
                        in_dollar_quote = True
                        current_stmt.append('$' + dollar_tag + '$')
                        i = tag_end + 1
                        continue
                else:
                    tag_start = i + 1
                    tag_end = tag_start
                    while tag_end < len(content) and content[tag_end] != '$':
                        tag_end += 1
                    if tag_end < len(content):
                        closing_tag = content[tag_start:tag_end]
                        if closing_tag == dollar_tag:
                            current_stmt.append('$' + closing_tag + '$')
                            in_dollar_quote = False
                            dollar_tag = None
                            i = tag_end + 1
                            continue

            if not in_dollar_quote:
                if char == "'" and not in_double_quote:
                    in_single_quote = not in_single_quote
                elif char == '"' and not in_single_quote:
                    in_double_quote = not in_double_quote

            if char == ';' and not in_single_quote and not in_double_quote and not in_dollar_quote:
                stmt = ''.join(current_stmt).strip()
                if stmt:
                    statements.append(stmt)
                current_stmt = []
            else:
                current_stmt.append(char)

            i += 1

        if current_stmt:
            stmt = ''.join(current_stmt).strip()
            if stmt:
                statements.append(stmt)

        return statements

    def execute_sql_file(self, cursor, filename: str) -> bool:
        """
        Execute all statements from a SQL file (reads and executes the entire file)
        Similar to TypeORM's pattern: read SQL file and execute it

        Args:
            cursor: Database cursor
            filename: Name of the SQL file to execute (relative to sql/ directory)

        Returns:
            True if all statements executed successfully
        """
        try:
            script = self.read_sql_file(filename)

            statements = self.get_sql_statements(filename)
            for statement in statements:
                if statement.strip():
                    cursor.execute(statement)
            return True
        except Exception as e:
            raise Exception(f"Error executing SQL file {filename}: {str(e)}")

    def execute_sql(self, cursor, sql: str) -> bool:
        """
        Execute a raw SQL statement

        Args:
            cursor: Database cursor
            sql: SQL statement to execute

        Returns:
            True if executed successfully
        """
        try:
            cursor.execute(sql)
            return True
        except Exception as e:
            raise Exception(f"Error executing SQL: {str(e)}")


BaseMigration = MigrationInterface
