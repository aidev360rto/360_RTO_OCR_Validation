-- Zoho Form Leads Table
-- Migration: 037_zoho_form_leads.sql
-- Created: 2026-05-22
-- Purpose: Receive and persist Zoho Forms webhook submissions before syncing to Zoho CRM.
--          This makes your app the single source of truth for all inbound leads.

CREATE TABLE IF NOT EXISTS zoho_form_leads (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    -- Identity
    email               TEXT NULL,
    first_name          TEXT NULL,
    last_name           TEXT NULL,
    phone               TEXT NULL,
    company_name        TEXT NULL,

    -- UTM / Marketing Attribution
    utm_source          TEXT NULL,
    utm_medium          TEXT NULL,
    utm_campaign        TEXT NULL,
    utm_content         TEXT NULL,
    utm_term            TEXT NULL,

    -- Page context
    landing_page_url    TEXT NULL,
    referrer_url        TEXT NULL,

    -- Which Zoho Form triggered this
    form_name           TEXT NULL,
    form_id             TEXT NULL,

    -- Full raw webhook payload for debugging / replay
    raw_payload         JSONB NULL,

    -- CRM sync tracking
    crm_synced          BOOLEAN NOT NULL DEFAULT FALSE,
    crm_synced_at       TIMESTAMP WITH TIME ZONE NULL,
    crm_record_id       TEXT NULL,   -- Zoho Validation_360 record ID
    crm_contact_id      TEXT NULL,   -- Zoho Contacts record ID
    crm_sync_error      TEXT NULL,

    -- Status: received | synced | failed | duplicate
    status              TEXT NOT NULL DEFAULT 'received',

    created_at          TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_zoho_form_leads_email      ON zoho_form_leads(email);
CREATE INDEX IF NOT EXISTS idx_zoho_form_leads_crm_synced ON zoho_form_leads(crm_synced);
CREATE INDEX IF NOT EXISTS idx_zoho_form_leads_created_at ON zoho_form_leads(created_at);
