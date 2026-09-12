"""
Zoho Forms Webhook Controller
==============================
Receives POST submissions from Zoho Forms, persists them to the zoho_form_leads
table, then syncs the lead to Zoho CRM's Validation_360 module in the background.

Webhook URL to configure in Zoho Forms:
    POST /api/zoho-form-webhook

Flow:
    Zoho Forms → POST /api/zoho-form-webhook
                → Save to zoho_form_leads (DB)
                → Background: upsert Validation_360 + Contacts in Zoho CRM

Security:
    Set ZOHO_WEBHOOK_SECRET in .env and configure the same value as a custom
    header in Zoho Forms (X-Zoho-Webhook-Secret). Leave blank to skip verification
    during local development.
"""

import os
import uuid
import logging
import datetime
import threading

from flask import Blueprint, request, jsonify
from database.engine import SessionLocal
from database.models import ZohoFormLead

logger = logging.getLogger(__name__)

zoho_webhook_bp = Blueprint("zoho_webhook", __name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _verify_webhook_secret() -> bool:
    """
    Optional shared-secret guard.
    Configure ZOHO_WEBHOOK_SECRET in .env and the matching header value in
    Zoho Forms → Integrations → Webhook → Custom Headers:
        Header: X-Zoho-Webhook-Secret
        Value:  <your secret>
    """
    expected = os.getenv("ZOHO_WEBHOOK_SECRET", "").strip()
    if not expected:
        return True  # Skip verification in dev when secret not set
    received = request.headers.get("X-Zoho-Webhook-Secret", "")
    return received == expected


def _extract_field(payload: dict, *keys: str, default=None):
    """
    Try multiple key names against the payload (Zoho Forms field names can vary
    depending on how the field label is typed in the form builder).
    """
    for key in keys:
        val = payload.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return default


def _parse_lead_from_payload(payload: dict) -> dict:
    """
    Map incoming Zoho Forms / WordPress payload keys → our canonical lead fields.
    Supports nested payload wrappers (data, payload, form_data, fields, field_values, result)
    and handles multiple field label aliases.
    """
    if isinstance(payload, dict):
        for wrapper_key in ["data", "payload", "form_data", "fields", "field_values", "result"]:
            sub = payload.get(wrapper_key)
            if isinstance(sub, dict):
                for k, v in sub.items():
                    if k not in payload:
                        payload[k] = v

    email = _extract_field(
        payload, 
        "Email", "email", "Email_Address", "EmailAddress", "email_address", 
        "user_email", "your_email", "your-email", "contact_email", "customer_email",
        "SingleLine", "SingleLine1", "Email1", "Email_1"
    )
    if email:
        from utils.user_service import normalize_email
        email = normalize_email(email)

    first_name = _extract_field(
        payload, 
        "First_Name", "first_name", "First Name", "Name_First", "Name", 
        "SingleLine1", "first-name", "your-name", "fname"
    )
    last_name = _extract_field(
        payload, 
        "Last_Name", "last_name", "Last Name", "Name_Last", 
        "SingleLine2", "last-name", "your-lastname", "lname"
    )
    phone = _extract_field(
        payload, 
        "Phone", "phone", "Phone_Number", "Mobile", "PhoneNumber", 
        "phone_number", "contact_phone", "your-phone", "mobile"
    )
    company_name = _extract_field(
        payload, 
        "Company", "company_name", "Organization", "RTO_Name", "Company_Name", 
        "organization", "company", "rto_name", "rto"
    )

    # If full name was supplied in first_name (e.g. "John Doe") and last_name is empty
    if first_name and not last_name and " " in first_name.strip():
        parts = first_name.strip().split(" ", 1)
        first_name = parts[0]
        last_name = parts[1]

    return {
        "email":            email,
        "first_name":       first_name,
        "last_name":        last_name,
        "phone":            phone,
        "company_name":     company_name,

        # UTM parameters — Zoho Forms captures these via hidden fields
        "utm_source":       _extract_field(payload, "utm_source", "UTM_Source", "utm-source"),
        "utm_medium":       _extract_field(payload, "utm_medium", "UTM_Medium", "utm-medium"),
        "utm_campaign":     _extract_field(payload, "utm_campaign", "UTM_Campaign", "utm-campaign"),
        "utm_content":      _extract_field(payload, "utm_content", "UTM_Content", "utm-content"),
        "utm_term":         _extract_field(payload, "utm_term", "UTM_Term", "utm-term"),

        # Page context — also typically captured as hidden fields
        "landing_page_url": _extract_field(payload, "landing_page", "Landing_Page", "Page_URL", "landing_page_url"),
        "referrer_url":     _extract_field(payload, "referrer", "Referrer", "Referrer_URL", "referrer_url"),

        # Zoho Forms metadata (sent in webhook body automatically)
        "form_name":        _extract_field(payload, "formName", "form_name", "Form_Name"),
        "form_id":          _extract_field(payload, "formId",   "form_id",   "Form_ID"),
    }


def _format_zoho_datetime(dt):
    """Return a Zoho CRM datetime without microseconds."""
    if not dt:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.isoformat(timespec="seconds")


def _first_zoho_result(response):
    try:
        data = response.json().get("data") or []
    except ValueError:
        return {}
    return data[0] if data else {}


def _safe_json_dict(res):
    try:
        return res.json()
    except Exception:
        return {"raw_text": res.text[:500] if res and hasattr(res, 'text') else "No response text"}


def _sync_lead_to_crm(lead_id: str):
    """
    Background task: upsert this lead into Zoho CRM (Validation_360 + Contacts).
    Updates the zoho_form_leads row with the result.
    """
    from crm_integration.zoho_service import ZohoCRMService
    from database.models import User, CouponRedemption
    from sqlalchemy import func, desc

    db = SessionLocal()
    try:
        lead = db.query(ZohoFormLead).filter(ZohoFormLead.id == uuid.UUID(lead_id)).first()
        if not lead:
            logger.error(f"[zoho_webhook] Lead {lead_id} not found for CRM sync")
            return

        if not lead.email:
            logger.error(f"[zoho_webhook] Lead {lead_id} missing email address for CRM sync")
            lead.status = "failed"
            lead.crm_sync_error = "Email address missing from payload"
            db.commit()
            return

        zoho = ZohoCRMService()
        token = zoho._get_access_token()
        if not token:
            logger.error(f"[zoho_webhook] Could not get Zoho access token for lead {lead_id}")
            lead.status = "failed"
            lead.crm_sync_error = "OAuth token fetch failed"
            db.commit()
            return

        email_lock = zoho._get_email_lock(lead.email)
        with email_lock:
            shadow_rec_id, shadow_con_id = zoho._find_shadowed_record_ids(lead.email, db)
            if shadow_con_id and not lead.crm_contact_id:
                lead.crm_contact_id = shadow_con_id
                db.commit()
            if shadow_rec_id and not lead.crm_record_id:
                lead.crm_record_id = shadow_rec_id
                db.commit()

            headers = {
                "Authorization": f"Zoho-oauthtoken {token}",
                "Content-Type":  "application/json",
            }

            first_name_val = lead.first_name or (lead.email.split("@")[0] if lead.email else "Lead")
            last_name_val = lead.last_name or (lead.first_name or (lead.email.split("@")[0] if lead.email else "Lead"))

            # --- Upsert Contact ---
            contact_data = {
                "First_Name": first_name_val,
                "Last_Name":  last_name_val,
                "Email":      lead.email,
                "Phone":      lead.phone,
                "Lead_Source": "wordpress website",
                "Company":    lead.company_name,
                "utm_source":  lead.utm_source,
                "utm_medium":  lead.utm_medium,
                "utm_campaign": lead.utm_campaign,
                "utm_content": lead.utm_content,
                "utm_term":    lead.utm_term,
            }
            if lead.crm_contact_id:
                contact_data["id"] = lead.crm_contact_id
            contact_data = {k: v for k, v in contact_data.items() if v}

            import requests as req
            api_domain = os.getenv("ZOHO_API_DOMAIN", "https://www.zohoapis.com")

            c_res = req.post(
                f"{api_domain}/crm/v2/Contacts/upsert",
                headers=headers,
                json={"data": [contact_data], "duplicate_check_fields": ["Email"]},
            )
            if c_res.status_code == 401:
                token = zoho._get_access_token()
                if token:
                    headers["Authorization"] = f"Zoho-oauthtoken {token}"
                    c_res = req.post(
                        f"{api_domain}/crm/v2/Contacts/upsert",
                        headers=headers,
                        json={"data": [contact_data], "duplicate_check_fields": ["Email"]},
                    )

            contact_id = lead.crm_contact_id
            if c_res.status_code in [200, 201, 202]:
                c_data = _safe_json_dict(c_res)
                if c_data.get("data") and c_data["data"][0].get("details"):
                    contact_id = c_data["data"][0]["details"].get("id")
                    lead.crm_contact_id = contact_id
                    db.commit()
                    zoho._propagate_zoho_ids(lead.email, contact_id=contact_id, db=db)

            # --- Check if user exists in DB for promo & coupon redemption info ---
            user_row = db.query(User).filter(func.lower(User.email) == lead.email.lower()).first() if lead.email else None
            
            last_coupon = None
            first_coupon = None
            coupon_stats = None
            if user_row:
                coupon_stats = db.query(
                    func.count(CouponRedemption.id).label('count'),
                    func.sum(CouponRedemption.amount_saved).label('total_saved')
                ).filter(CouponRedemption.user_id == user_row.id).first()

                last_coupon = db.query(CouponRedemption).filter(
                    CouponRedemption.user_id == user_row.id
                ).order_by(desc(CouponRedemption.redeemed_at)).first()

                first_coupon = db.query(CouponRedemption).filter(
                    CouponRedemption.user_id == user_row.id
                ).order_by(CouponRedemption.redeemed_at).first()

            total_coupon_count = (coupon_stats.count or 0) if coupon_stats else 0
            total_coupon_savings = ((coupon_stats.total_saved or 0) / 100.0) if coupon_stats and coupon_stats.total_saved else 0.0

            # Differentiate between Form 1 (Website Visit) and Form 2 (Promo Form)
            form_name_lower = (lead.form_name or "").lower()
            raw_keys = [k.lower() for k in (lead.raw_payload or {}).keys()]
            is_promo_form = (
                "promo" in form_name_lower
                or "discount" in form_name_lower
                or "coupon" in form_name_lower
                or "offer" in form_name_lower
                or any(k in ["promo", "promo_code", "coupon", "discount", "promotion_code"] for k in raw_keys)
                or (user_row and user_row.is_promo_user)
            )

            # Ensure user_row is flagged as promo user if form was submitted
            if user_row and not user_row.is_promo_user:
                user_row.is_promo_user = True
                db.commit()

            lead_stage = "Lead - Promo Form Submitted" if is_promo_form else "Lead - Website visit"
            is_promo_flag = True
            promo_status = "Redeemed" if total_coupon_count > 0 else ("Form Submitted (Unredeemed)" if is_promo_flag else "No Promo")

            # --- Upsert Validation_360 record ---
            v360_data = {
                "Email":               lead.email,
                "Name":                f"{first_name_val} {last_name_val}".strip(),
                "First_Name":          first_name_val,
                "Last_Name":           last_name_val,
                "Phone":               lead.phone,
                "Company_Name":        lead.company_name,
                "Lead_Source":         "wordpress website",
                "Validation360_Lead_Stage": lead_stage,
                "Current_Stage":       "ACTIVE",
                "Signup_At":           _format_zoho_datetime(lead.created_at),
                # UTM fields
                "UTM_Source":          lead.utm_source,
                "UTM_Medium":          lead.utm_medium,
                "UTM_Campaign":        lead.utm_campaign,
                "UTM_Content":         lead.utm_content,
                "UTM_Term":            lead.utm_term,
                # Page context
                "Landing_Page_URL":    lead.landing_page_url,
                "Referrer_URL":        lead.referrer_url,
                # Promo & Coupon Redemption Status
                "Is_Promo_User":       is_promo_flag,
                "Has_Used_Coupon":     total_coupon_count > 0,
                "Promo_Redemption_Status": promo_status,
                "Last_Redeemed_Coupon_Code": last_coupon.coupon_code if last_coupon else None,
                "Last_Coupon_Discount_Amount": (last_coupon.amount_saved / 100.0) if last_coupon else 0.0,
                "Coupon_Redeemed_At": _format_zoho_datetime(last_coupon.redeemed_at) if last_coupon else None,
                "Total_Coupon_Redemptions_Count": total_coupon_count,
                "Total_Coupon_Discount_Savings": total_coupon_savings,
                "Last_Discount_Type": last_coupon.discount_type if last_coupon else None,
                "First_Redeemed_Coupon_Code": first_coupon.coupon_code if first_coupon else None,
                "First_Coupon_Redeemed_At": _format_zoho_datetime(first_coupon.redeemed_at) if first_coupon else None,
            }
            if contact_id:
                v360_data["Related_Contact"] = contact_id

            if lead.crm_record_id:
                v360_data["id"] = lead.crm_record_id

            v360_data = {k: v for k, v in v360_data.items() if v is not None}

            # --- Search for existing record to avoid duplication in custom module ---
            if lead.email and not lead.crm_record_id:
                search_url = f"{api_domain}/crm/v2/Validation_360/search"
                search_params = {"criteria": f"(Email:equals:{lead.email})"}
                try:
                    search_res = req.get(search_url, headers=headers, params=search_params)
                    if search_res.status_code == 401:
                        token = zoho._get_access_token()
                        if token:
                            headers["Authorization"] = f"Zoho-oauthtoken {token}"
                            search_res = req.get(search_url, headers=headers, params=search_params)
                    if search_res.status_code == 200:
                        search_data = _safe_json_dict(search_res)
                        if search_data.get("data") and len(search_data["data"]) > 0:
                            records = search_data["data"]
                            # Sort by ID (oldest first)
                            records.sort(key=lambda x: x.get("id", ""))
                            existing_id = records[0]["id"]
                            v360_data["id"] = existing_id
                            lead.crm_record_id = existing_id
                            db.commit()
                            logger.info(f"[zoho_webhook] Found existing Zoho Validation_360 record {existing_id} for email {lead.email} via search")
                            
                            # Clean up subsequent duplicates if any exist
                            if len(records) > 1:
                                duplicate_ids = [r["id"] for r in records[1:]]
                                delete_url = f"{api_domain}/crm/v2/Validation_360?ids={','.join(duplicate_ids)}"
                                req.delete(delete_url, headers=headers)
                                logger.info(f"[zoho_webhook] Deleted duplicate Validation_360 records: {duplicate_ids}")
                except Exception as e:
                    logger.warning(f"[zoho_webhook] Error searching/deduplicating Validation_360 record: {e}")

            v_res = req.post(
                f"{api_domain}/crm/v2/Validation_360/upsert",
                headers=headers,
                json={"data": [v360_data], "duplicate_check_fields": ["Email"]},
            )

            if v_res.status_code == 401:
                token = zoho._get_access_token()
                if token:
                    headers["Authorization"] = f"Zoho-oauthtoken {token}"
                    v_res = req.post(
                        f"{api_domain}/crm/v2/Validation_360/upsert",
                        headers=headers,
                        json={"data": [v360_data], "duplicate_check_fields": ["Email"]},
                    )

            v_result = _first_zoho_result(v_res)
            sync_success = v_res.status_code in [200, 201, 202] and v_result.get("status") == "success"
            if sync_success:
                if v_result.get("details"):
                    rec_id = v_result["details"].get("id")
                    if rec_id:
                        lead.crm_record_id = rec_id
                lead.crm_synced    = True
                lead.crm_synced_at = datetime.datetime.now(datetime.timezone.utc)
                lead.status        = "synced"
                lead.crm_sync_error = None
                db.commit()
                zoho._propagate_zoho_ids(lead.email, record_id=lead.crm_record_id, contact_id=contact_id, db=db)
                logger.info(f"[zoho_webhook] Lead {lead_id} synced to CRM (record={lead.crm_record_id})")
            else:
                lead.status = "failed"
                lead.crm_sync_error = v_res.text[:500]
                logger.error(f"[zoho_webhook] CRM upsert failed for lead {lead_id}: {v_res.text}")

            db.commit()

        # --- Record in zoho_sync_logs table ---
        try:
            zoho._log_sync_attempt(
                user_id=str(user_row.id) if user_row else None,
                module="Validation_360",
                action="form_lead_upsert",
                status="SUCCESS" if sync_success else "FAILED",
                payload=v360_data,
                response=_safe_json_dict(v_res),
                error_message=None if sync_success else v_res.text[:500]
            )
        except Exception as log_err:
            logger.error(f"[zoho_webhook] Failed recording zoho_sync_logs: {log_err}")

    except Exception as e:
        logger.exception(f"[zoho_webhook] Unexpected error syncing lead {lead_id}: {e}")
        try:
            db.rollback()
            lead = db.query(ZohoFormLead).filter(ZohoFormLead.id == uuid.UUID(lead_id)).first()
            if lead:
                lead.status = "failed"
                lead.crm_sync_error = str(e)[:500]
                db.commit()
        except Exception as rollback_err:
            logger.error(f"[zoho_webhook] Failed recording lead failure status: {rollback_err}")
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------

@zoho_webhook_bp.route("/api/zoho-form-webhook", methods=["GET", "POST"])
@zoho_webhook_bp.route("/api/zono-form-webhook", methods=["GET", "POST"])
def receive_zoho_form():
    """
    Endpoint configured as the webhook URL in Zoho Forms.

    Accepts JSON or form-encoded payloads (Zoho Forms supports both).
    Saves the submission to zoho_form_leads, then fires a background CRM sync.

    Returns 200 immediately so Zoho Forms does not retry.
    """
    if request.method == "GET":
        return jsonify({
            "success": True,
            "message": "Zoho Forms webhook endpoint is available",
            "canonical_url_path": "/api/zoho-form-webhook",
        }), 200

    # --- Optional secret verification ---
    if not _verify_webhook_secret():
        logger.warning("[zoho_webhook] Invalid webhook secret — request rejected")
        return jsonify({"success": False, "error": "Unauthorized"}), 401

    if request.path == "/api/zono-form-webhook":
        logger.warning("[zoho_webhook] Received request on typo alias /api/zono-form-webhook; update Zoho Forms to /api/zoho-form-webhook")

    # --- Parse payload (JSON or form-encoded) ---
    if request.is_json:
        payload = request.get_json(silent=True) or {}
    else:
        payload = request.form.to_dict()

    if not payload:
        logger.warning("[zoho_webhook] Empty payload received")
        return jsonify({"success": False, "error": "Empty payload"}), 400

    logger.info(f"[zoho_webhook] Received form submission: {list(payload.keys())}")

    # --- Map payload → lead fields ---
    fields = _parse_lead_from_payload(payload)

    # --- Persist to DB ---
    db = SessionLocal()
    try:
        lead = ZohoFormLead(
            email            = fields["email"],
            first_name       = fields["first_name"],
            last_name        = fields["last_name"],
            phone            = fields["phone"],
            company_name     = fields["company_name"],
            utm_source       = fields["utm_source"],
            utm_medium       = fields["utm_medium"],
            utm_campaign     = fields["utm_campaign"],
            utm_content      = fields["utm_content"],
            utm_term         = fields["utm_term"],
            landing_page_url = fields["landing_page_url"],
            referrer_url     = fields["referrer_url"],
            form_name        = fields["form_name"],
            form_id          = fields["form_id"],
            raw_payload      = payload,
            status           = "received",
        )
        db.add(lead)
        db.commit()
        db.refresh(lead)
        lead_id = str(lead.id)
        logger.info(f"[zoho_webhook] Saved lead {lead_id} (email={fields['email']})")
    except Exception as e:
        db.rollback()
        logger.exception(f"[zoho_webhook] Failed to save lead: {e}")
        return jsonify({
            "success": False,
            "error": "DB error",
            "detail": "Could not save Zoho Forms submission. Check that migration 037_zoho_form_leads has been applied.",
        }), 500
    finally:
        db.close()

    # --- Synchronous CRM sync with background thread fallback ---
    try:
        _sync_lead_to_crm(lead_id)
    except Exception as sync_err:
        logger.error(f"[zoho_webhook] Real-time sync exception for lead {lead_id}: {sync_err}. Spawning background fallback thread.")
        thread = threading.Thread(target=_sync_lead_to_crm, args=(lead_id,), daemon=True)
        thread.start()

    return jsonify({"success": True, "lead_id": lead_id}), 200
