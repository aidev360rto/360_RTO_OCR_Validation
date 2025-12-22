# Database Migrations

This directory contains database migration SQL files and the migration runner tool.

## Structure

```
migrations/
├── __init__.py
├── migrate.py          # Migration runner script
├── README.md
└── sql/                # SQL migration files
    ├── 000_create_migrations_table.sql
    └── 001_create_users_table.sql
```

## Usage

### Run Migrations

Run all pending migrations:

```bash
# From project root
python migrations/migrate.py run

# Or from migrations directory
python migrate.py run
```

Run with `--force` to continue even if a migration fails:

```bash
python migrations/migrate.py run --force
```

### Generate New Migration

Create a new migration file:

```bash
python migrations/migrate.py generate add_user_role_column
```

This will create a new file like `006_add_user_role_column.sql` in the `migrations/sql/` directory.

### Check Migration Status

View which migrations have been executed:

```bash
python migrations/migrate.py status
```

## Migration File Naming

Migration files should follow this pattern:
- `NNN_description.sql` where `NNN` is a zero-padded 3-digit number
- Examples:
  - `001_create_users_table.sql`
  - `002_add_email_index.sql`
  - `010_alter_validation_results.sql`

## SQL File Format

Each SQL file can contain multiple SQL statements separated by semicolons:

```sql
-- Migration: 006_add_user_role_column.sql
-- Description: Add role column to users table
-- Created: 2024-01-15 10:30:00

ALTER TABLE users ADD COLUMN IF NOT EXISTS role VARCHAR(50) DEFAULT 'user';

CREATE INDEX IF NOT EXISTS idx_users_role ON users(role);
```

## Migration Tracking

The system uses a `schema_migrations` table to track which migrations have been executed. This table is automatically created when you run your first migration.

## Best Practices

1. **Always use IF NOT EXISTS**: Use `CREATE TABLE IF NOT EXISTS`, `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`, etc., to make migrations idempotent.

2. **Order matters**: Migrations run in alphabetical/numerical order. Ensure your numbering reflects dependencies.

3. **Test migrations**: Test your migrations on a development database before running on production.

4. **One change per migration**: Keep migrations focused on a single logical change.

5. **Add comments**: Include clear descriptions at the top of each SQL file.

6. **Never modify executed migrations**: Once a migration has been run, don't modify it. Create a new migration instead.

## Example Workflow

1. **Create a new migration**:
   ```bash
   python migrations/migrate.py generate add_phone_to_users
   ```

2. **Edit the generated SQL file** (`migrations/sql/006_add_phone_to_users.sql`):
   ```sql
   ALTER TABLE users ADD COLUMN IF NOT EXISTS phone VARCHAR(20);
   CREATE INDEX IF NOT EXISTS idx_users_phone ON users(phone);
   ```

3. **Check status**:
   ```bash
   python migrations/migrate.py status
   ```

4. **Run migrations**:
   ```bash
   python migrations/migrate.py run
   ```

5. **Verify**:
   ```bash
   python migrations/migrate.py status
   ```

## Integration with Application

You can also run migrations programmatically in your application:

```python
from migrations.migrate import MigrationRunner

runner = MigrationRunner()
runner.run_migrations()
```

## Troubleshooting

### Migration fails with "relation already exists"

This usually means the migration was partially executed. Check the migration status and the database state. You may need to manually fix the state or use `IF NOT EXISTS` clauses.

### Need to rerun a migration

If you need to rerun a migration, you can manually remove it from the `schema_migrations` table:

```sql
DELETE FROM schema_migrations WHERE migration_name = '001_create_users_table.sql';
```

Then run migrations again. However, ensure the migration SQL is idempotent (uses IF NOT EXISTS, etc.).

