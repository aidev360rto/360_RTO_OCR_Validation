-- Migration: Add publisher_name column to documents table
-- Description: Store the resource publisher (e.g., CAQA, VET Resources, Compliant Learning Resources).
--              Field is optional so existing records remain valid without a publisher.

ALTER TABLE documents ADD COLUMN IF NOT EXISTS publisher_name VARCHAR(255);
