INSERT INTO roles (name, description)
VALUES ('super_admin', 'Super Administrator with platform-wide access across all organizations')
ON CONFLICT (name) DO NOTHING;
