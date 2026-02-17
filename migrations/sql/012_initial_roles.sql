-- Migration: 012_initial_roles.sql
-- Description: Setup initial roles: user, moderator, and super_admin

ALTER TABLE roles
ADD COLUMN IF NOT EXISTS slug TEXT;

DELETE FROM roles
WHERE name = 'super_admin';


INSERT INTO roles (name, description, slug)
VALUES
    ('User', 'Standard user with basic access', 'user'),
    ('Admin', 'Admin with access to manage content and users within an organization', 'admin'),
    ('Super Admin', 'Super Administrator with platform-wide access across all organizations', 'super_admin')
ON CONFLICT (name) DO NOTHING;
 

-- Description: Seed initial credit packages for purchase
INSERT INTO credit_packages (id, name, credits, price, is_active)
VALUES
    (gen_random_uuid(), 'Basic', 1, 4.99, TRUE),
    (gen_random_uuid(), 'Pro', 3, 17.99, TRUE),
    (gen_random_uuid(), 'Enterprise', 10, 79.99, TRUE)
ON CONFLICT (name)
DO UPDATE SET
    credits = EXCLUDED.credits,
    price = EXCLUDED.price;


-- Description: Remove credit-related columns from organizations table
ALTER TABLE organizations 
DROP COLUMN IF EXISTS total_credits,
DROP COLUMN IF EXISTS used_credits,
DROP COLUMN IF EXISTS remaining_credits;

