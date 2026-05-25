-- Create organizations table
CREATE TABLE IF NOT EXISTS organizations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL UNIQUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Insert default organization '360 rto' if it doesn't exist
INSERT INTO organizations (name)
VALUES ('360 rto')
ON CONFLICT (name) DO NOTHING;

-- Add organization_id to users table
ALTER TABLE users 
ADD COLUMN IF NOT EXISTS organization_id UUID REFERENCES organizations(id);

-- Assign default organization to existing users (optional, but good for consistency)
UPDATE users 
SET organization_id = (SELECT id FROM organizations WHERE name = '360 rto')
WHERE organization_id IS NULL;
