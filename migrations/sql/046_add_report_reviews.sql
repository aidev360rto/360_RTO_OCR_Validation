-- Migration: 046_add_report_reviews.sql
-- Description: Create report_reviews table for capturing 1-5 star ratings and reviews after report generation, and add review tracking fields to zoho_sync_logs.

CREATE TABLE IF NOT EXISTS report_reviews (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    document_id UUID REFERENCES documents(id) ON DELETE SET NULL,
    demo_session_id UUID REFERENCES demo_sessions(id) ON DELETE SET NULL,
    processing_run_id UUID REFERENCES processing_runs(id) ON DELETE SET NULL,
    rating INTEGER NOT NULL CHECK (rating >= 1 AND rating <= 5),
    review_text TEXT NULL,
    is_synced_to_zoho BOOLEAN DEFAULT FALSE,
    zoho_synced_at TIMESTAMP WITH TIME ZONE NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_report_reviews_user_id ON report_reviews(user_id);
CREATE INDEX IF NOT EXISTS idx_report_reviews_document_id ON report_reviews(document_id);
CREATE INDEX IF NOT EXISTS idx_report_reviews_demo_session_id ON report_reviews(demo_session_id);
CREATE INDEX IF NOT EXISTS idx_report_reviews_created_at ON report_reviews(created_at);

-- Add rating & review metrics tracking columns to zoho_sync_logs
ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS latest_rating INTEGER;
ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS latest_review_text TEXT;
ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS average_rating NUMERIC;
ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS total_reviews_count INTEGER DEFAULT 0;
