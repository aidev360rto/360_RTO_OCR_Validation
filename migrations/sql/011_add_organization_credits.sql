-- Migration to add credit columns to organizations table
ALTER TABLE organizations 
ADD COLUMN IF NOT EXISTS total_credits INT NOT NULL DEFAULT 0,
ADD COLUMN IF NOT EXISTS used_credits INT NOT NULL DEFAULT 0,
ADD COLUMN IF NOT EXISTS remaining_credits INT NOT NULL DEFAULT 0;

UPDATE organizations o
SET 
    total_credits = (
        SELECT COALESCE(SUM(cw.total_credits), 0)
        FROM users u
        JOIN credit_wallet cw ON u.id = cw.client_id
        WHERE u.organization_id = o.id
    ),
    used_credits = (
        SELECT COALESCE(SUM(cw.used_credits), 0)
        FROM users u
        JOIN credit_wallet cw ON u.id = cw.client_id
        WHERE u.organization_id = o.id
    ),
    remaining_credits = (
        SELECT COALESCE(SUM(cw.available_credits), 0)
        FROM users u
        JOIN credit_wallet cw ON u.id = cw.client_id
        WHERE u.organization_id = o.id
    );
