"""
Demo Controller - Flask Blueprint for Demo API Endpoints
Handles demo upload, processing, status, results, and upgrade flows.
"""

import os
import logging
import json
import threading
import time
from flask import Blueprint, request, jsonify, session, current_app, render_template, Response
from werkzeug.utils import secure_filename

from demo.demo_service import (
    attach_upload_to_demo_session,
    create_demo_session,
    create_or_update_demo_lead,
    get_demo_session,
    update_demo_session_status,
    update_demo_session_email_status,
    save_demo_results,
    is_session_valid,
    upgrade_demo_to_full,
    get_demo_results_for_display,
    get_demo_to_full_mapping,
    get_latest_demo_session_by_email,
    get_demo_counter_limit,
    get_demo_usage_count_by_email,
    demo_session_has_been_taken,
    persist_pinned_demo_files,
    resolve_demo_session_for_upgrade,
    is_demo_unlimited_for_email,
)
from demo.demo_graph import run_demo_graph
from utils.email_service import EmailService, BCC_ADDRESS
from utils.user_service import normalize_email, get_user_by_email, validate_email
from modules.admin.audit_service import log_audit


def _pin_and_refresh_demo_session(demo_session: dict, tg_paths: list, uoc_path) -> dict:
    """Pin uploaded files to a session folder and reload session paths from DB."""
    if not demo_session:
        return demo_session
    session_id = demo_session.get('id')
    upload_folder = current_app.config.get('UPLOAD_FOLDER', 'uploads')
    pinned = persist_pinned_demo_files(session_id, tg_paths, uoc_path, upload_folder=upload_folder)
    if pinned:
        tg_path_str, uoc_path_pinned = pinned
        demo_session['trainer_guide_path'] = tg_path_str
        demo_session['uoc_path'] = uoc_path_pinned
    return demo_session


def get_base_url() -> str:
    """
    Return the public base URL used for building absolute links.
    Prefers APP_BASE_URL env var (must be an HTTPS production domain).
    Falls back to request.host_url when running locally without the env var.
    The returned value always has a trailing slash stripped.
    """
    configured = os.environ.get('APP_BASE_URL', '').strip().rstrip('/')
    if configured:
        return configured
    # Fallback: use whatever host Flask sees (works for local dev)
    return request.host_url.rstrip('/')

logger = logging.getLogger(__name__)


def _session_utm_fields():
    return {
        'utm_source': session.get('utm_source'),
        'utm_medium': session.get('utm_medium'),
        'utm_campaign': session.get('utm_campaign'),
        'utm_content': session.get('utm_content'),
        'utm_term': session.get('utm_term'),
    }

# In-memory cache: demo_session_id -> {'email_sent': bool}
# Cleared on server restart – acceptable for demo use
_processing_status_cache: dict = {}

# Artificial delay (seconds) before demo agents run.
# Ensures user waits for the configured delay and email arrives after that window.
DEMO_PROCESSING_DELAY_SECONDS = int(os.environ.get('DEMO_PROCESSING_DELAY_SECONDS', 600))

demo_bp = Blueprint('demo', __name__)

ALLOWED_EXTENSIONS = {'pdf', 'docx', 'doc'}


def allowed_file(filename: str) -> bool:
    """Check if file extension is allowed."""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def _run_demo_background(app, demo_session_id: str, request_host_url: str) -> None:
    """
    Background thread: immediately runs demo agents, then waits for the
    remainder of DEMO_PROCESSING_DELAY_SECONDS before sending the email
    and marking the session as done.

    This ensures:
      - AI processing happens concurrently with the user-facing wait period.
      - The email/result are never revealed early (minimum delay window).
    Requires the Flask application object for app_context().
    """
    with app.app_context():
        start_time = time.monotonic()
        try:
            logger.info(
                f"[BG-DEMO] Session {demo_session_id}: "
                f"starting agents immediately (delay window = {DEMO_PROCESSING_DELAY_SECONDS}s)."
            )
            
            # Initial audit log
            log_audit(None, "DEMO_GENERATE", f"Background processing started for session: {demo_session_id}", metadata={"session_id": str(demo_session_id), "status": "started"})

            demo_session = get_demo_session(demo_session_id)
            if not demo_session:
                logger.error(f"[BG-DEMO] Session {demo_session_id} not found.")
                return

            # ── Step 1: Run agents right away ──────────────────────────────
            tg_path_str = demo_session.get('trainer_guide_path')
            tg_file_paths = tg_path_str.split(';') if tg_path_str else []
            input_state = {
                'uoc_file_path': demo_session.get('uoc_path'),
                'extract_uoc_file_path': 'TempData/uoc_extraction_result.json',
                'uoc_code': demo_session.get('uoc_code'),
                'uoc_title': None,
                'uoc_code_is_true': None,
                'tg_file_path': tg_file_paths,
                'store_name': 'Demo Trainer Guide',
                'expiry_days': 1,
                'industry_context': demo_session.get('industry_context'),
                'is_demo': True
            }

            result = run_demo_graph(input_state)

            if not result:
                update_demo_session_status(demo_session_id, 'failed')
                logger.error(f"[BG-DEMO] Graph returned no result for session {demo_session_id}.")
                log_audit(None, "VALIDATION_FAILED", f"Graph returned no result for session: {demo_session_id}", metadata={"session_id": str(demo_session_id)})
                return

            log_audit(None, "DEMO_GENERATE", f"AI Agents completed for session: {demo_session_id}", metadata={"session_id": str(demo_session_id), "status": "agents_done"})

            save_demo_results(demo_session_id, result)
            results = get_demo_results_for_display(demo_session_id)
            logger.info(f"[BG-DEMO] Agents complete for session: {demo_session_id}")

            # Audit log
            user_email = demo_session.get('email')
            log_audit(
                user_id=None,
                action_type='DEMO_GENERATE',
                description=f"Demo report generated for session: {demo_session_id}",
                ip_address=None,
                user_agent=None,
                metadata={
                    'demo_session_id': demo_session_id,
                    'email': user_email,
                    'uoc_code': demo_session.get('uoc_code')
                }
            )

            # ── Step 2: Pre-generate PDF while still inside the wait window ──
            pdf_bytes = None
            uoc_code = demo_session.get('uoc_code', 'Unknown_UOC')
            if user_email:
                try:
                    import asyncio
                    from utils.pdf_generator import generate_demo_pdf

                    logger.info(f"[BG-DEMO] Session {demo_session_id}: generating PDF during wait window (2m timeout).")
                    # Use a timeout to prevent hanging the whole thread if Playwright stalls
                    pdf_bytes = asyncio.run(
                        asyncio.wait_for(
                            generate_demo_pdf(
                                app, results, uoc_code, demo_session_id,
                                base_url=request_host_url, email=user_email
                            ),
                            timeout=60.0
                        )
                    )
                    logger.info(f"[BG-DEMO] Session {demo_session_id}: PDF ready ({len(pdf_bytes) if pdf_bytes else 0} bytes).")
                except asyncio.TimeoutError:
                    logger.error(f"[BG-DEMO] PDF generation timed out for session {demo_session_id}")
                    log_audit(None, "VALIDATION_FAILED", f"PDF generation timed out for session {demo_session_id}", metadata={"session_id": str(demo_session_id)})
                except Exception as pdf_err:
                    logger.error(f"[BG-DEMO] PDF generation error for session {demo_session_id}: {pdf_err}")
                    log_audit(None, "VALIDATION_FAILED", f"PDF generation error for session {demo_session_id}: {str(pdf_err)}", metadata={"session_id": str(demo_session_id)})

            # ── Step 3: Wait for the remainder of the delay window ────────
            elapsed = time.monotonic() - start_time
            remaining = DEMO_PROCESSING_DELAY_SECONDS - elapsed
            if remaining > 0:
                logger.info(
                    f"[BG-DEMO] Session {demo_session_id}: agents + PDF done in {elapsed:.0f}s. "
                    f"Holding for {remaining:.0f}s more before notifying user."
                )
                time.sleep(remaining)
            else:
                logger.info(
                    f"[BG-DEMO] Session {demo_session_id}: agents + PDF took {elapsed:.0f}s "
                    f"(exceeded delay window). Sending email immediately."
                )

            # ── Step 4: Send email with pre-generated PDF ──────────────────
            email_sent = False
            if user_email:
                try:
                    assessment_url = f"{request_host_url.rstrip('/')}/free-validation/assessment/{demo_session_id}"
                    subject = f"Your Validation360 report is ready — {uoc_code}"
                    body = (
                        f"Hello,\n\n"
                        f"Your demo assessment for the uploaded Trainer Guide has been successfully generated.\n\n"
                        f"You can view your results by clicking the link below:\n"
                        f"{assessment_url}\n\n"
                        f"We have also attached a PDF report for your reference.\n\n"
                        f"Thank you,\n"
                        f"Validation360 Team"
                    )

                    from datetime import datetime
                    current_date = datetime.now().strftime("%d %b %Y")

                    html_body = f"""<body style="margin:0; padding:0; background-color:#f4f6f8; font-family:Arial, sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#f4f6f8; padding:40px 0;">
    <tr>
      <td align="center">
        <!-- Main Container -->
        <table width="600" cellpadding="0" cellspacing="0" border="0" style="background-color:#ffffff; border-radius:8px; overflow:hidden; border: 1px solid #e0e0e0;">
          
          <!-- Header (Top dark blue) -->
          <tr>
            <td style="background-color:#0f2c4a; color:#a1b4c7; padding:20px; font-size:13px;">
              <div style="margin-bottom: 5px;"><span style="color:#ffffff;">From:</span> support@validation360.au</div>
              <table width="100%" cellpadding="0" cellspacing="0" border="0">
                <tr>
                  <td align="left" style="color:#a1b4c7;"><span style="color:#ffffff;">To:</span> {user_email}</td>
                  <td align="right" style="color:#a1b4c7;">{current_date}</td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- Header (Second dark blue) -->
          <tr>
            <td style="background-color:#144066; color:#ffffff; padding:20px; font-size:16px; font-weight:bold;">
              Your Validation360 report is ready — {uoc_code}
            </td>
          </tr>

          <!-- Body -->
          <tr>
            <td style="padding:30px; color:#333333; font-size:15px; line-height:1.5;">
              <p style="margin-top:0;">Hi {user_email.split('@')[0]},</p>

              <p>
                The validation report for <strong>{uoc_code}</strong> is ready. View your results using the link below, or open the PDF attached to this email.
              </p>

              <!-- Button -->
              <p style="margin: 25px 0;">
                <a href="{assessment_url}" style="background-color:#144066; color:#ffffff; padding:12px 24px; text-decoration:none; border-radius:6px; display:inline-block; font-weight:bold;">
                  View your report
                </a>
              </p>

              <p style="color:#333333;"><a href="{assessment_url}" clicktracking="off" style="color:#144066; text-decoration:underline;">{assessment_url}</a></p>

              <!-- Attachment Box -->
              <table width="100%" cellpadding="15" cellspacing="0" style="background-color:#f9f9f9; border-radius:6px; margin: 25px 0; border: 1px solid #eeeeee;">
                <tr>
                  <td width="40" valign="middle">
                    <a href="{assessment_url}" clicktracking="off" style="text-decoration:none;">
                      <div style="background-color:#144066; border-radius:4px; padding:10px; display:inline-block; text-align:center; width:24px; height:24px; line-height:24px;">
                        <span style="color:#ffffff; font-size:11px; font-weight:bold; font-family:Arial, sans-serif; display:block;">PDF</span>
                      </div>
                    </a>
                  </td>
                  <td valign="middle">
                    <a href="{assessment_url}" clicktracking="off" style="text-decoration:none; color:#144066;">
                      <strong style="font-size:14px; text-decoration:underline;">Validation_Report_{uoc_code}.pdf</strong><br>
                      <span style="font-size:12px; color:#666;">Check your email attachments or click here to view online</span>
                    </a>
                  </td>
                </tr>
              </table>

              <!-- Highlight Box -->
              <table width="100%" cellpadding="15" cellspacing="0" style="margin-top:15px; border-left:4px solid #f39c12; background-color:#ffffff; box-shadow: 0 1px 3px rgba(0,0,0,0.1);">
                <tr>
                  <td style="font-size:14px; color:#444;">
                    This is a free test report. It includes the compliance status dashboard and a findings overview across all five domains. The full requirement-by-requirement analysis and rectification guidance are available with a credit.
                  </td>
                </tr>
              </table>

              <p style="margin-top:30px; margin-bottom:0;">
                Thank you,<br>
                <strong>Validation360 Team</strong>
              </p>
            </td>
          </tr>

          <!-- Footer -->
          <tr>
            <td style="padding:20px 30px; font-size:12px; color:#666; background-color:#ffffff; border-top: 1px solid #eeeeee;">
              <table width="100%" cellpadding="0" cellspacing="0" border="0">
                <tr>
                  <td valign="middle" width="40">
                    <div style="background-color:#144066; color:white; font-weight:bold; font-size:10px; padding:6px; border-radius:4px; text-align:center;">V360</div>
                  </td>
                  <td valign="middle" style="padding-left:10px;">
                    <strong style="color:#333;">Validation360</strong> &nbsp;Level 1, 67 Lytton Road, East Brisbane QLD 4169
                  </td>
                </tr>
              </table>
              <p style="margin-top:20px; margin-bottom:0;">
                <a href="#" style="color:#666; text-decoration:none;">Privacy Policy</a>
              </p>
            </td>
          </tr>

        </table>
      </td>
    </tr>
  </table>
</body>"""

                    from utils.email_service import app as email_app
                    if pdf_bytes:
                        success, message = EmailService.send_email_with_attachment(
                            email_app, subject, [user_email], body,
                            attachment_data=pdf_bytes,
                            attachment_filename=f"Validation_Report_{uoc_code}.pdf",
                            attachment_content_type="application/pdf",
                            html_body=html_body,
                            bcc=[BCC_ADDRESS]
                        )
                    else:
                        # Fallback: send email without attachment if PDF generation failed
                        logger.warning(f"[BG-DEMO] Sending email without attachment for session {demo_session_id} (PDF missing)")
                        success, message = EmailService.send_text_email(
                            email_app, subject, [user_email], 
                            f"Your report is ready! View it here: {assessment_url}",
                            bcc=[BCC_ADDRESS]
                        )
                        # We still want the nice HTML body even if PDF is missing
                        if html_body:
                             from flask_mail import Message, Mail
                             from utils.email_service import mail
                             with email_app.app_context():
                                 msg = Message(subject=subject, recipients=[user_email], html=html_body, bcc=[BCC_ADDRESS])
                                 mail.send(msg)
                             success, message = True, "Email sent (no attachment)"
                    email_sent = success
                    update_demo_session_email_status(demo_session_id, success, error_message=None if success else message)
                    if success:
                        logger.info(f"[BG-DEMO] Email sent to {user_email} for session {demo_session_id}")
                        log_audit(None, "DEMO_GENERATE", f"Email successfully sent to {user_email} for session: {demo_session_id}", metadata={"session_id": str(demo_session_id), "email": user_email})
                    else:
                        logger.error(f"[BG-DEMO] Email failed for {user_email}: {message}")
                        log_audit(None, "VALIDATION_FAILED", f"Email failed for {user_email} (Session: {demo_session_id}): {message}", metadata={"session_id": str(demo_session_id), "email": user_email, "error": message})
                except Exception as email_err:
                    update_demo_session_email_status(demo_session_id, False, error_message=str(email_err))
                    logger.error(f"[BG-DEMO] Email error for session {demo_session_id}: {email_err}")
                    log_audit(None, "VALIDATION_FAILED", f"Email exception for {user_email} (Session: {demo_session_id}): {str(email_err)}", metadata={"session_id": str(demo_session_id), "email": user_email, "error": str(email_err)})

            # Cache result so /free-validation/status/ can return email_sent
            _processing_status_cache[demo_session_id] = {
                'email_sent': email_sent,
                'pdf_bytes': pdf_bytes
            }

        except Exception as exc:
            logger.error(f"[BG-DEMO] Unhandled error for session {demo_session_id}: {exc}")
            # If we haven't even finished agents, mark as failed
            demo_session = get_demo_session(demo_session_id)
            if demo_session and demo_session.get('status') == 'demo_processing':
                update_demo_session_status(demo_session_id, 'failed')
            return

        # FINALLY: Always mark session as done if we got this far
        # This ensures the frontend doesn't hang in 'demo_processing' for 25 minutes
        update_demo_session_status(demo_session_id, 'demo_done')


@demo_bp.route('/', methods=['GET'])
def demo_page():
    email = request.args.get("email")
    if email and ' ' in email:
        email = email.replace(' ', '+')

    if email:
        session["demo_email"] = email

    tc_agreed = request.args.get('agreed') == 'true' or session.get('tc_agreed') == True
    
    if request.args.get('agreed') == 'true':
        session['tc_agreed'] = True
        tc_agreed = True

    return render_template("demo.html", email=email, tc_agreed=tc_agreed, delay_seconds=DEMO_PROCESSING_DELAY_SECONDS)


@demo_bp.route('/capture-lead', methods=['POST'])
def capture_demo_lead():
    """
    Capture a visitor as a lead after email + terms acceptance, even before
    they upload files or run the demo.
    """
    try:
        data = request.get_json(silent=True) or {}
        email_raw = data.get('email') or request.form.get('email') or request.args.get('email') or ''
        email = normalize_email(email_raw)

        raw_accept_terms = data.get('accept_terms')
        if raw_accept_terms is None:
            raw_accept_terms = request.form.get('accept_terms')
        if raw_accept_terms is None:
            raw_accept_terms = data.get('agreed') or request.form.get('agreed') or request.args.get('agreed') or request.args.get('accept_terms')

        if isinstance(raw_accept_terms, bool):
            accept_terms = raw_accept_terms
        elif isinstance(raw_accept_terms, (int, float)):
            accept_terms = bool(raw_accept_terms)
        elif isinstance(raw_accept_terms, str):
            accept_terms = raw_accept_terms.lower() in ['true', '1', 'yes', 'on']
        else:
            accept_terms = True if email else False

        if not email or not validate_email(email):
            return jsonify({'success': False, 'error': 'Valid email is required'}), 400

        if not accept_terms:
            return jsonify({'success': False, 'error': 'Terms must be accepted'}), 400

        session['demo_email'] = email
        session['tc_agreed'] = True

        existing_user = get_user_by_email(email)
        if existing_user:
            try:
                from crm_integration.zoho_service import ZohoCRMService
                ZohoCRMService().sync_in_background(str(existing_user['id']))
            except Exception as ze:
                logger.error(f"Failed to trigger Zoho sync for existing lead user {email}: {ze}")

            return jsonify({
                'success': True,
                'already_registered': True,
                'message': 'Existing app user found; Zoho sync queued.'
            }), 200

        lead = create_or_update_demo_lead(
            email=email,
            accept_terms=True,
            origin_source=session.get('origin_source', 'direct'),
            **_session_utm_fields()
        )

        if not lead:
            return jsonify({'success': False, 'error': 'Failed to save lead'}), 500

        log_audit(
            user_id=None,
            action_type='USER_TRACKING',
            description=f"Demo lead captured for email: {email}",
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent'),
            metadata={'demo_session_id': lead.get('id'), 'origin_source': lead.get('origin_source'), 'email': email}
        )

        return jsonify({
            'success': True,
            'demo_session_id': lead.get('id'),
            'message': 'Lead saved and Zoho sync queued.'
        }), 201

    except Exception as e:
        logger.error(f"Demo lead capture error: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


@demo_bp.route('/contact-support', methods=['POST'])
def contact_support():
    """Send a support request when a user hits the free validation limit."""
    try:
        data = request.get_json(silent=True) or {}
        email = (data.get('email') or request.form.get('email') or session.get('demo_email') or '').strip().lower()
        support_email = os.getenv('SUPPORT_EMAIL', 'support@validation360.au')
        subject = 'Free Test Credit Used'
        body = (
            "A user has reached the free validation assessment limit and requested support.\n\n"
            f"User email: {email or 'Not provided'}\n"
        )

        from utils.email_service import app as email_app
        success, message = EmailService.send_text_email(
            email_app, subject, [support_email], body, bcc=[BCC_ADDRESS]
        )

        if success:
            log_audit(
                user_id=None,
                action_type='USER_TRACKING',
                description=f"Free validation support request from: {email or 'unknown'}",
                ip_address=request.remote_addr,
                user_agent=request.headers.get('User-Agent'),
                metadata={'email': email, 'support_email': support_email}
            )
            return jsonify({'success': True, 'message': 'Support request sent.'}), 200

        return jsonify({'success': False, 'error': message or 'Failed to send support request'}), 500

    except Exception as e:
        logger.error(f"Contact support error: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


@demo_bp.route('/assessment/<demo_session_id>', methods=['GET'])
def demo_assessment_page(demo_session_id: str):
    """
    Render the demo assessment results page.
    
    Args:
        demo_session_id: UUID of the demo session
    
    Returns:
        Rendered assessment page with results or error page
    """
    try:
        # Get demo session
        session = get_demo_session(demo_session_id)
        
        if not session:
            return render_template('demo.html', error='Demo session not found. Please start a new demo.'), 404
        
        # Check if session has results
        if session.get('status') not in ['demo_done', 'upgraded', 'converted']:
            return render_template('demo.html', error='Demo processing not complete. Please wait or start a new demo.'), 400
        
        # Get formatted results
        results = get_demo_results_for_display(demo_session_id)
        
        if not results:
            return render_template('demo.html', error='No results available for this demo session.'), 404
        
        # Render assessment page with results
        email = session.get('email') or request.args.get('email')
        return render_template('demo_assessment.html', 
                             demo_session_id=demo_session_id,
                             results=results,
                             session=session,
                             email=email)
        
    except Exception as e:
        logger.error(f"Demo assessment page error: {e}")
        return render_template('demo.html', error='An error occurred loading your results.'), 500


@demo_bp.route('/upload', methods=['POST'])
def demo_upload():
    """
    Upload Trainer Guide + UoC for demo processing.
    
    Request (multipart/form-data):
        - trainer_guide: PDF/DOC/DOCX file (required)
        - uoc: PDF/DOC/DOCX file (optional)
        - uoc_code: string (optional, required if no uoc file)
        - industry_context: string (optional)
        - email: string (optional, for later upgrade)
    
    Returns:
        JSON with demo_session_id on success
    """
    tg_paths = []
    uoc_path = None
    try:
        # Get trainer guide files (required, up to 5)
        tg_files = request.files.getlist('trainer_guide')
        if not tg_files or all(f.filename == '' for f in tg_files):
            return jsonify({
                'success': False,
                'error': 'Trainer Guide file is required'
            }), 400
            
        if len(tg_files) > 5:
            return jsonify({
                'success': False,
                'error': 'Maximum 5 Trainer Guide files allowed'
            }), 400

        for f in tg_files:
            if f and f.filename != '':
                if not allowed_file(f.filename):
                    return jsonify({
                        'success': False,
                        'error': 'Trainer Guide files must be PDF, DOC, or DOCX'
                    }), 400
        
        # Create uploads directory if needed
        upload_folder = current_app.config.get('UPLOAD_FOLDER', 'uploads')
        demo_folder = os.path.join(upload_folder, 'demo')
        os.makedirs(demo_folder, exist_ok=True)
        
        # Save Trainer Guides
        for tg_file in tg_files:
            if tg_file and tg_file.filename != '':
                tg_filename = f"demo_{secure_filename(tg_file.filename)}"
                tg_path = os.path.abspath(os.path.join(demo_folder, tg_filename))
                tg_file.save(tg_path)
                tg_paths.append(tg_path)

        tg_path_str = ';'.join(tg_paths)
        
        # Handle UoC file or code
        uoc_file = request.files.get('uoc')
        uoc_code = request.form.get('uoc_code', '').strip()
        
        if uoc_file and uoc_file.filename != '':
            if allowed_file(uoc_file.filename):
                uoc_filename = f"demo_{secure_filename(uoc_file.filename)}"
                uoc_path = os.path.abspath(os.path.join(demo_folder, uoc_filename))
                uoc_file.save(uoc_path)
            else:
                # Cleanup TG files
                for path in tg_paths:
                    if os.path.exists(path):
                        os.remove(path)
                return jsonify({
                    'success': False,
                    'error': 'UoC file must be PDF, DOC, or DOCX'
                }), 400
        elif not uoc_code:
            # Cleanup TG files
            for path in tg_paths:
                if os.path.exists(path):
                    os.remove(path)
            return jsonify({
                'success': False,
                'error': 'Provide either a UoC file or UoC code'
            }), 400
        
        # Get optional fields
        industry_context = request.form.get('industry_context', '').strip() or None
        email = normalize_email(request.form.get('email', '')) or None
        current_demo_counter = 0
        # Fallback: use the email stored in Flask session when the demo page loaded with ?email=
        if not email:
            from flask import session as flask_session
            email = flask_session.get('demo_email') or None
        
        # Logic for existing users check
        if email:
            from utils.user_service import get_user_by_email
            from demo.demo_service import get_latest_demo_session_by_email
            
            # 1. Check if user already exists in users table (fully registered)
            user = get_user_by_email(email)
            if user:
                # Clean up files
                for path in tg_paths:
                    if os.path.exists(path):
                        os.remove(path)
                if uoc_path and os.path.exists(uoc_path):
                    os.remove(uoc_path)
                return jsonify({
                    'success': False,
                    'error_code': 'DEMO_EXISTS_REGISTERED',
                    'error': 'This email is already registered. Please login to generate more assessments.'
                }), 400
            
            demo_limit = get_demo_counter_limit()
            demos_taken = get_demo_usage_count_by_email(email)
            is_unlimited = is_demo_unlimited_for_email(email)

            if not is_unlimited and demos_taken >= demo_limit:
                latest_demo = get_latest_demo_session_by_email(email)
                demo_session_id = str(latest_demo.get('id')) if latest_demo and latest_demo.get('id') else None
                for path in tg_paths:
                    if os.path.exists(path):
                        os.remove(path)
                if uoc_path and os.path.exists(uoc_path):
                    os.remove(uoc_path)
                return jsonify({
                    'success': False,
                    'error_code': 'DEMO_LIMIT_REACHED',
                    'error': f'You have already used your {demo_limit} free demo validations with this email. Please register or login to continue.',
                    'demo_limit': demo_limit,
                    'demo_count': demos_taken,
                    'demo_session_id': demo_session_id
                }), 400

            current_demo_counter = demos_taken + 1

            # Reuse a lead-only session when the visitor accepted terms but has not taken a demo yet.
            existing_demo = get_latest_demo_session_by_email(email)
            if (
                existing_demo
                and existing_demo.get('is_demo')
                and not existing_demo.get('is_registered')
                and not demo_session_has_been_taken(existing_demo)
            ):
                demo_session = attach_upload_to_demo_session(
                    session_id=existing_demo.get('id'),
                    trainer_guide_path=tg_path_str,
                    uoc_path=uoc_path,
                    uoc_code=uoc_code or None,
                    industry_context=industry_context,
                    accept_terms=session.get('tc_agreed', False),
                    origin_source=session.get('origin_source', 'direct'),
                    demo_counter=current_demo_counter,
                    **_session_utm_fields()
                )

                if not demo_session:
                    for path in tg_paths:
                        if os.path.exists(path):
                            os.remove(path)
                    if uoc_path:
                        os.remove(uoc_path)
                    return jsonify({
                        'success': False,
                        'error': 'Failed to update demo lead with uploaded files'
                    }), 500

                demo_session = _pin_and_refresh_demo_session(demo_session, tg_paths, uoc_path)
                logger.info(f"Demo lead updated with upload: {demo_session.get('id')}")

                return jsonify({
                    'success': True,
                    'demo_session_id': demo_session.get('id'),
                    'status': demo_session.get('status'),
                    'expires_at': demo_session.get('expires_at'),
                    'demo_counter': current_demo_counter,
                    'demo_limit': demo_limit,
                    'message': 'Demo session updated. Call /free-validation/process/{demo_session_id} to start processing.'
                }), 201

        # Create demo session in database
        demo_session = create_demo_session(
            trainer_guide_path=tg_path_str,
            uoc_path=uoc_path,
            uoc_code=uoc_code or None,
            industry_context=industry_context,
            email=email,
            accept_terms=session.get('tc_agreed', False),
            origin_source=session.get('origin_source', 'direct'),
            demo_counter=current_demo_counter if email else 0,
            **_session_utm_fields()
        )
        
        if not demo_session:
            # Cleanup files
            for path in tg_paths:
                if os.path.exists(path):
                    os.remove(path)
            if uoc_path and os.path.exists(uoc_path):
                os.remove(uoc_path)
            return jsonify({
                'success': False,
                'error': 'Failed to create demo session'
            }), 500
        
        demo_session = _pin_and_refresh_demo_session(demo_session, tg_paths, uoc_path)
        logger.info(f"Demo session created: {demo_session.get('id')}")
        
        # Log source tracking for the demo session
        source = session.get('origin_source', 'direct')
        log_audit(
            user_id=None,
            action_type='USER_TRACKING',
            description=f"Demo session origin: {source}",
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent'),
            metadata={'demo_session_id': demo_session.get('id'), 'origin_source': source, 'email': email}
        )
        
        return jsonify({
            'success': True,
            'demo_session_id': demo_session.get('id'),
            'status': demo_session.get('status'),
            'expires_at': demo_session.get('expires_at'),
            'message': 'Demo session created. Call /free-validation/process/{demo_session_id} to start processing.'
        }), 201
        
    except Exception as e:
        logger.error(f"Demo upload error: {e}")
        # Clean up files in case of exceptions
        for path in tg_paths:
            if os.path.exists(path):
                try:
                    os.remove(path)
                except Exception:
                    pass
        if uoc_path and os.path.exists(uoc_path):
            try:
                os.remove(uoc_path)
            except Exception:
                pass
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@demo_bp.route('/process/<demo_session_id>', methods=['POST'])
def demo_process(demo_session_id: str):
    """
    Kick off background demo processing with a 10-minute delay.
    Returns HTTP 202 immediately; the frontend polls /free-validation/status/ for completion.

    Args:
        demo_session_id: UUID of the demo session

    Returns:
        202 JSON with processing_started=True, or 200 if already done.
    """
    try:
        # Validate session
        is_valid, error = is_session_valid(demo_session_id)
        if not is_valid:
            return jsonify({
                'success': False,
                'error': error
            }), 400

        # Get session data
        demo_session = get_demo_session(demo_session_id)
        if not demo_session:
            return jsonify({
                'success': False,
                'error': 'Demo session not found'
            }), 404

        # If already processed, return immediately with cached email_sent
        if demo_session.get('status') in ['demo_done', 'converted']:
            results = get_demo_results_for_display(demo_session_id)
            cached = _processing_status_cache.get(demo_session_id, {})
            return jsonify({
                'success': True,
                'already_done': True,
                'message': 'Demo already processed',
                'email_sent': cached.get('email_sent', False),
                'email': demo_session.get('email'),
                'results': results
            }), 200

        # If a background thread is already running, don't start another
        if demo_session.get('status') == 'demo_processing':
            return jsonify({
                'success': True,
                'message': 'Processing already in progress',
                'processing_started': True
            }), 202

        # Mark as processing
        update_demo_session_status(demo_session_id, 'demo_processing')

        # Periodic cleanup of old stuck sessions
        try:
            from database.engine import SessionLocal
            from database.models import DemoSession
            from datetime import datetime, timedelta, timezone
            s = SessionLocal()
            try:
                two_hours_ago = datetime.now(timezone.utc) - timedelta(hours=2)
                stuck = s.query(DemoSession).filter(DemoSession.status == 'demo_processing', DemoSession.created_at < two_hours_ago).all()
                for sess in stuck:
                    previous_status = sess.status
                    sess.status = 'failed'
                    logger.warning(f"Marked orphaned demo session {sess.id} as failed during cleanup.")
                    try:
                        log_audit(
                            None,
                            'VALIDATION_FAILED',
                            f"Demo session marked failed during cleanup: {sess.id}",
                            metadata={
                                'demo_session_id': str(sess.id),
                                'email': sess.email,
                                'uoc_code': sess.uoc_code,
                                'previous_status': previous_status,
                                'status': 'failed',
                                'reason': 'orphaned_demo_processing_cleanup'
                            }
                        )
                    except Exception as audit_error:
                        logger.error(f"Failed to create audit log for orphaned demo session {sess.id}: {audit_error}")
                s.commit()
            except Exception as inner_err:
                s.rollback()
                logger.error(f"Error during orphaned demo session cleanup iteration: {inner_err}")
            finally:
                s.close()
        except Exception as e:
            logger.error(f"Failed to cleanup orphaned demo sessions: {e}")

        # Launch background thread: 10-min delay → agents → email
        app = current_app._get_current_object()
        # Use APP_BASE_URL from env so email links are always the public HTTPS URL,
        # not the local-network Flask address (e.g. http://172.20.x.x:5000).
        host_url = get_base_url()

        thread = threading.Thread(
            target=_run_demo_background,
            args=(app, demo_session_id, host_url),
            daemon=True
        )
        thread.start()

        logger.info(f"Background processing thread launched for demo session: {demo_session_id}")

        return jsonify({
            'success': True,
            'message': 'Demo processing started in the background. Poll /free-validation/status/ for updates.',
            'processing_started': True,
            'estimated_wait_minutes': DEMO_PROCESSING_DELAY_SECONDS // 60
        }), 202

    except Exception as e:
        logger.error(f"Demo process error: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@demo_bp.route('/status/<demo_session_id>', methods=['GET'])
def demo_status(demo_session_id: str):
    """
    Get demo session status.
    Includes email and email_sent once processing is complete, so the
    frontend knows which success modal to show after polling.

    Args:
        demo_session_id: UUID of the demo session

    Returns:
        JSON with session status, email, email_sent, and metadata
    """
    try:
        session_data = get_demo_session(demo_session_id)

        if not session_data:
            return jsonify({
                'success': False,
                'error': 'Demo session not found'
            }), 404

        cached = _processing_status_cache.get(demo_session_id, {})

        return jsonify({
            'success': True,
            'demo_session_id': demo_session_id,
            'status': session_data.get('status'),
            'created_at': session_data.get('created_at'),
            'expires_at': session_data.get('expires_at'),
            'uoc_code': session_data.get('uoc_code'),
            'email': session_data.get('email'),
            'email_sent': cached.get('email_sent', False),
            'has_result': session_data.get('eapc_result_json') is not None
        }), 200

    except Exception as e:
        logger.error(f"Demo status error: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@demo_bp.route('/results/<demo_session_id>', methods=['GET'])
def demo_results(demo_session_id: str):
    """
    Get demo results with locked sections.
    
    Args:
        demo_session_id: UUID of the demo session
    
    Returns:
        JSON with EAPC result and locked section indicators
    """
    try:
        is_valid, error = is_session_valid(demo_session_id)
        if not is_valid:
            return jsonify({
                'success': False,
                'error': error
            }), 400
        
        results = get_demo_results_for_display(demo_session_id)
        
        if not results:
            return jsonify({
                'success': False,
                'error': 'No results available'
            }), 404
        
        return jsonify({
            'success': True,
            'results': results
        }), 200
        
    except Exception as e:
        logger.error(f"Demo results error: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@demo_bp.route('/upgrade/<demo_session_id>', methods=['POST'])
def demo_upgrade(demo_session_id: str):
    """
    Upgrade demo session to full production pipeline.
    Requires authenticated user with credits.
    """
    try:
        from flask import session as flask_session
        from utils.token_service import validate_access_token
        from utils.user_service import get_user_by_email
        from modules.credit_system import get_wallet
        
        # Validate authentication
        access_token = request.cookies.get('access_token')
        if not access_token:
            return jsonify({
                'success': False,
                'error': 'Authentication required. Please login or register to upgrade.',
                'requires_auth': True
            }), 401
        
        is_valid, payload, error = validate_access_token(access_token)
        if not is_valid:
            return jsonify({
                'success': False,
                'error': 'Invalid or expired session. Please login again.',
                'requires_auth': True
            }), 401
        
        email = payload.get('sub')
        user = get_user_by_email(email)
        if not user:
            return jsonify({
                'success': False,
                'error': 'User not found'
            }), 404
        
        user_id = str(user['id'])
        
        # Check credits
        wallet = get_wallet(user_id)
        if not wallet or wallet.get('available_credits', 0) < 1:
            return jsonify({
                'success': False,
                'error': 'Insufficient credits. Please purchase credits to upgrade.',
                'requires_credits': True
            }), 402
        
        # Validate demo session
        is_valid, error = is_session_valid(demo_session_id)
        if not is_valid:
            # If already upgraded, we can still redirect to results
            session_data = get_demo_session(demo_session_id)
            if session_data and session_data.get('status') == 'upgraded':
                 mapping = get_demo_to_full_mapping(demo_session_id)
                 if mapping:
                     doc_id = mapping.get('document_id')
                     pr_id = mapping.get('processing_run_id')
                     session_data, tg_paths = resolve_demo_session_for_upgrade(email, demo_session_id)
                     if tg_paths:
                         flask_session['uploaded'] = {
                             'trainer_guide': tg_paths,
                             'uoc': (session_data or {}).get('uoc_path'),
                             'uoc_code': (session_data or {}).get('uoc_code'),
                             'industry_context': (session_data or {}).get('industry_context'),
                             'document_id': doc_id,
                             'processing_run_id': pr_id,
                             'user_id': user_id,
                             'request_host_url': get_base_url(),
                         }
                     return jsonify({
                         'success': True,
                         'message': 'Demo already upgraded',
                         'document_id': doc_id,
                         'redirect_url': f'/dashboard?auto_start=true&document_id={doc_id}'
                     }), 200
            
            return jsonify({
                'success': False,
                'error': error
            }), 400
        
        session_data, tg_paths = resolve_demo_session_for_upgrade(email, demo_session_id)
        if not session_data or not tg_paths:
            stored = (get_demo_session(demo_session_id) or {}).get('trainer_guide_path')
            logger.error(
                f"Demo upgrade blocked: trainer guide not found for session {demo_session_id} "
                f"(stored path: {stored}, email: {email})"
            )
            return jsonify({
                'success': False,
                'error': 'Trainer Guide file is missing on the server. Please re-upload from the demo page and try again.'
            }), 400

        resolved_session_id = session_data.get('id')
        if resolved_session_id and resolved_session_id != demo_session_id:
            logger.info(
                f"Demo upgrade: using session {resolved_session_id} instead of {demo_session_id} for {email}"
            )
            demo_session_id = resolved_session_id

        upload_folder = current_app.config.get('UPLOAD_FOLDER', 'uploads')
        pinned = persist_pinned_demo_files(
            demo_session_id,
            tg_paths,
            session_data.get('uoc_path'),
            upload_folder=upload_folder,
        )
        if pinned:
            tg_path_str, uoc_path_pinned = pinned
            tg_paths = tg_path_str.split(';')
            session_data['trainer_guide_path'] = tg_path_str
            session_data['uoc_path'] = uoc_path_pinned

        # Upgrade demo to full (creates records)
        upgrade_result = upgrade_demo_to_full(demo_session_id, user_id)
        
        if not upgrade_result:
            return jsonify({
                'success': False,
                'error': 'Failed to upgrade demo session'
            }), 500
        
        doc_id = upgrade_result.get('document_id')
        pr_id = upgrade_result.get('processing_run_id')

        uoc_resolved = upgrade_result.get('uoc_path') or session_data.get('uoc_path')
        if uoc_resolved and not os.path.exists(uoc_resolved):
            uoc_basename = os.path.basename(
                str(uoc_resolved).replace('/', os.sep).replace('\\', os.sep)
            )
            session_uoc = os.path.join(upload_folder, 'demo', str(demo_session_id), uoc_basename)
            if os.path.exists(session_uoc):
                uoc_resolved = os.path.abspath(session_uoc)

        flask_session['uploaded'] = {
            'trainer_guide': tg_paths,
            'uoc': uoc_resolved,
            'uoc_code': upgrade_result.get('uoc_code'),
            'industry_context': upgrade_result.get('industry_context'),
            'document_id': doc_id,
            'processing_run_id': pr_id,
            'user_id': user_id,
            'request_host_url': get_base_url()
        }
        
        logger.info(f"Demo {demo_session_id} prepared for full upgrade. Document: {doc_id}")
        
        return jsonify({
            'success': True,
            'message': 'Demo upgraded. Initializing full validation...',
            'document_id': doc_id,
            'processing_run_id': pr_id,
            'redirect_url': f'/dashboard?auto_start=true&document_id={doc_id}'
        }), 200
        
    except Exception as e:
        logger.error(f"Demo upgrade error: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@demo_bp.route('/pdf/<demo_session_id>', methods=['GET'])
def demo_pdf_download(demo_session_id: str):
    """
    Serve the pre-generated PDF report or regenerate it if missing.
    """
    try:
        # 1. Try to get from cache first
        cached = _processing_status_cache.get(demo_session_id, {})
        pdf_bytes = cached.get('pdf_bytes')

        # 2. If not in cache, regenerate it
        if not pdf_bytes:
            logger.info(f"PDF not in cache for session {demo_session_id}, attempting to regenerate...")
            
            demo_session = get_demo_session(demo_session_id)
            if not demo_session:
                # Fallback: check if this session was upgraded
                from demo.demo_service import get_demo_to_full_mapping
                mapping = get_demo_to_full_mapping(demo_session_id)
                if mapping:
                    doc_id = mapping.get('document_id')
                    return f"""
                        <h3>Report Upgraded</h3>
                        <p>This demo report has been upgraded to a full assessment.</p>
                        <p>Please <a href="/assessment?doc_id={doc_id}">click here</a> to view your full results and download the complete report.</p>
                    """, 200
                
                logger.warning(f"PDF requested for non-existent session: {demo_session_id}")
                return f"""
                    <h3>Demo Session Not Found</h3>
                    <p>The demo session <strong>{demo_session_id}</strong> could not be found.</p>
                    <p>This usually happens if the session has expired (demos are kept for 24 hours) or if you are using an incorrect link.</p>
                    <p>Please <a href="/free-validation">start a new demo</a> to generate a new report.</p>
                """, 404

            if demo_session.get('status') not in ['demo_done', 'upgraded', 'converted']:
                 return f"<h3>Report Not Ready</h3><p>Your report is still being processed. Please wait a few minutes and try again.</p>", 400

            results = get_demo_results_for_display(demo_session_id)
            uoc_code = demo_session.get('uoc_code', 'Unknown_UOC')
            email = demo_session.get('email')

            import asyncio
            from utils.pdf_generator import generate_demo_pdf
            
            app = current_app._get_current_object()
            # Use the public HTTPS base URL, not the internal Flask server address.
            base_url = get_base_url()
            
            # Since this is a Flask route (likely synchronous), asyncio.run() is generally safe
            # unless the server itself is running an event loop.
            try:
                pdf_bytes = asyncio.run(
                    generate_demo_pdf(app, results, uoc_code, demo_session_id, base_url=base_url, email=email)
                )
            except RuntimeError as e:
                if "already running" in str(e):
                    # Fallback for environments with a running loop (e.g. some WSGI servers)
                    loop = asyncio.get_event_loop()
                    pdf_bytes = loop.run_until_complete(
                        generate_demo_pdf(app, results, uoc_code, demo_session_id, base_url=base_url, email=email)
                    )
                else:
                    raise e

        if not pdf_bytes:
            return "<h3>Error</h3><p>Failed to generate PDF.</p>", 500

        import io
        from flask import send_file
        
        # Get UoC code for filename
        demo_session = get_demo_session(demo_session_id)
        uoc_code = demo_session.get('uoc_code', 'Report') if demo_session else 'Report'
        
        return send_file(
            io.BytesIO(pdf_bytes),
            mimetype='application/pdf',
            as_attachment=True,
            download_name=f"Validation_Report_{uoc_code}.pdf"
        )

    except Exception as e:
        logger.error(f"Demo PDF download error for session {demo_session_id}: {e}", exc_info=True)
        import traceback
        return f"<h3>PDF Error</h3><p>{str(e)}</p><pre>{traceback.format_exc()}</pre>", 500
