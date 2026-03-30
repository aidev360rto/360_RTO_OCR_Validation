"""
Demo Controller - Flask Blueprint for Demo API Endpoints
Handles demo upload, processing, status, results, and upgrade flows.
"""

import os
import logging
import json
from flask import Blueprint, request, jsonify, session, current_app, render_template
from werkzeug.utils import secure_filename

from demo.demo_service import (
    create_demo_session,
    get_demo_session,
    update_demo_session_status,
    save_demo_results,
    is_session_valid,
    upgrade_demo_to_full,
    get_demo_results_for_display,
    get_demo_to_full_mapping,
    get_latest_demo_session_by_email
)
from demo.demo_graph import run_demo_graph
from utils.email_service import EmailService
from modules.admin.audit_service import log_audit

logger = logging.getLogger(__name__)

demo_bp = Blueprint('demo', __name__)

ALLOWED_EXTENSIONS = {'pdf', 'docx', 'doc'}


def allowed_file(filename: str) -> bool:
    """Check if file extension is allowed."""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


@demo_bp.route('/', methods=['GET'])
def demo_page():
    email = request.args.get("email")

    if email:
        session["demo_email"] = email

    tc_agreed = request.args.get('agreed') == 'true' or session.get('tc_agreed') == True
    
    if request.args.get('agreed') == 'true':
        session['tc_agreed'] = True
        tc_agreed = True

    return render_template("demo.html", email=email, tc_agreed=tc_agreed)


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
        if session.get('status') not in ['demo_done', 'upgraded']:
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
    try:
        # Get trainer guide file (required)
        tg_file = request.files.get('trainer_guide')
        if not tg_file or tg_file.filename == '':
            return jsonify({
                'success': False,
                'error': 'Trainer Guide file is required'
            }), 400
            
        if not allowed_file(tg_file.filename):
            return jsonify({
                'success': False,
                'error': 'Trainer Guide must be PDF, DOC, or DOCX'
            }), 400
        
        # Create uploads directory if needed
        upload_folder = current_app.config.get('UPLOAD_FOLDER', 'uploads')
        demo_folder = os.path.join(upload_folder, 'demo')
        os.makedirs(demo_folder, exist_ok=True)
        
        # Save Trainer Guide
        tg_filename = f"demo_{secure_filename(tg_file.filename)}"
        tg_path = os.path.join(demo_folder, tg_filename)
        tg_file.save(tg_path)
        
        # Handle UoC file or code
        uoc_file = request.files.get('uoc')
        uoc_path = None
        uoc_code = request.form.get('uoc_code', '').strip()
        
        if uoc_file and uoc_file.filename != '':
            if allowed_file(uoc_file.filename):
                uoc_filename = f"demo_{secure_filename(uoc_file.filename)}"
                uoc_path = os.path.join(demo_folder, uoc_filename)
                uoc_file.save(uoc_path)
            else:
                # Cleanup TG file
                os.remove(tg_path)
                return jsonify({
                    'success': False,
                    'error': 'UoC file must be PDF, DOC, or DOCX'
                }), 400
        elif not uoc_code:
            # Cleanup TG file
            os.remove(tg_path)
            return jsonify({
                'success': False,
                'error': 'Provide either a UoC file or UoC code'
            }), 400
        
        # Get optional fields
        industry_context = request.form.get('industry_context', '').strip() or None
        email = request.form.get('email', '').strip() or None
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
                return jsonify({
                    'success': False,
                    'error_code': 'DEMO_EXISTS_REGISTERED',
                    'error': 'This email is already registered. Please login to generate more assessments.'
                }), 400
            
            # 2. Check if a demo session exists but not registered
            existing_demo = get_latest_demo_session_by_email(email)
            if existing_demo:
                # If they have a demo but is_registered is False, they need to upgrade/register
                if existing_demo.get("is_demo") and not existing_demo.get("is_registered"):
                    # Clean up TG file if it was saved
                    if tg_path and os.path.exists(tg_path):
                        os.remove(tg_path)
                    if uoc_path and os.path.exists(uoc_path):
                        os.remove(uoc_path)
                    return jsonify({
                        'success': False,
                        'error_code': 'DEMO_EXISTS_NOT_REGISTERED',
                        'error': 'A demo report has already been generated for this email. Please register to unlock more features.',
                        'demo_session_id': existing_demo.get('id')
                    }), 400

        # Create demo session in database
        demo_session = create_demo_session(
            trainer_guide_path=tg_path,
            uoc_path=uoc_path,
            uoc_code=uoc_code or None,
            industry_context=industry_context,
            email=email,
            accept_terms=session.get('tc_agreed', False),
            origin_source=session.get('origin_source', 'direct')
        )
        
        if not demo_session:
            # Cleanup files
            os.remove(tg_path)
            if uoc_path:
                os.remove(uoc_path)
            return jsonify({
                'success': False,
                'error': 'Failed to create demo session'
            }), 500
        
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
            'message': 'Demo session created. Call /demo/process/{demo_session_id} to start processing.'
        }), 201
        
    except Exception as e:
        logger.error(f"Demo upload error: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500


@demo_bp.route('/process/<demo_session_id>', methods=['POST'])
def demo_process(demo_session_id: str):
    """
    Process demo session with EAPC-only graph.
    
    Args:
        demo_session_id: UUID of the demo session
    
    Returns:
        JSON with EAPC result and locked sections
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
        
        # Check if already processed
        if demo_session.get('status') == 'demo_done':
            results = get_demo_results_for_display(demo_session_id)
            return jsonify({
                'success': True,
                'message': 'Demo already processed',
                'results': results
            }), 200
        
        # Update status to processing
        update_demo_session_status(demo_session_id, 'demo_processing')
        
        # Build input state for demo graph (using dict compatible with InputState)
        input_state = {
            'uoc_file_path': demo_session.get('uoc_path'),
            'extract_uoc_file_path': 'TempData/uoc_extraction_result.json',
            'uoc_code': demo_session.get('uoc_code'),
            'uoc_title': None,
            'uoc_code_is_true': None,
            'tg_file_path': demo_session.get('trainer_guide_path'),
            'store_name': 'Demo Trainer Guide',
            'expiry_days': 1,  # Short expiry for demo
            'industry_context': demo_session.get('industry_context'),
            'is_demo': True
        }
        
        try:
            # Run demo graph (EAPC-only)
            result = run_demo_graph(input_state)
            
            # Save all results to session
            if result:
                save_demo_results(demo_session_id, result)
            else:
                update_demo_session_status(demo_session_id, 'failed')
                return jsonify({
                    'success': False,
                    'error': 'EAPC agent returned no output'
                }), 500
            
            # Get formatted results with locked sections
            results = get_demo_results_for_display(demo_session_id)

            logger.info(f"Demo processing complete for session: {demo_session_id}")
            
            # Audit log for demo generation
            user_email = demo_session.get('email')
            log_audit(
                user_id=None,  
                action_type='DEMO_GENERATE',
                description=f"Demo report generated for session: {demo_session_id}",
                ip_address=request.remote_addr,
                user_agent=request.headers.get('User-Agent'),
                metadata={'demo_session_id': demo_session_id, 'email': user_email, 'uoc_code': demo_session.get('uoc_code')}
            )
            
            user_email = demo_session.get('email')
            email_sent = False
            if user_email:
                try:
                    assessment_url = f"{request.host_url.rstrip('/')}/demo/assessment/{demo_session_id}"
                    subject = "Your Demo Assessment is Ready"
                    body = (
                        f"Hello,\n\n"
                        f"Your demo assessment for the uploaded Trainer Guide has been successfully generated.\n\n"
                        f"You can view your results by clicking the link below:\n"
                        f"{assessment_url}\n\n"
                        f"We have also attached a PDF report for your reference.\n\n"
                        f"Thank you,\n"
                        f"Validatio360 Team"
                    )
                    
                    # Generate the PDF attachment
                    import asyncio
                    from utils.pdf_generator import generate_demo_pdf
                    from flask import current_app
                    
                    uoc_code = demo_session.get('uoc_code', 'Unknown_UOC')
                    app_context = current_app._get_current_object()
                    
                    results = get_demo_results_for_display(demo_session_id)
                    
                    pdf_bytes = asyncio.run(generate_demo_pdf(app_context, results, uoc_code, demo_session_id, base_url=request.host_url, email=user_email))
                    
                    from utils.email_service import app as email_app
                    success, message = EmailService.send_email_with_attachment(
                        email_app,
                        subject,
                        [user_email],
                        body,
                        attachment_data=pdf_bytes,
                        attachment_filename=f"Demo_report_{uoc_code}.pdf",
                        attachment_content_type="application/pdf"
                    )
                    email_sent = success
                    if success:
                        logger.info(f"Notification email with PDF sent to {user_email} for demo session {demo_session_id}")
                    else:
                        logger.error(f"Failed to send email to {user_email}: {message}")
                except Exception as e:
                    logger.error(f"Failed to send email to {user_email}: {e}")
            
            return jsonify({
                'success': True,
                'message': 'Demo processing complete',
                'results': results,
                'email_sent': email_sent,
                'demo_session_id': demo_session_id
            }), 200
            
        except Exception as graph_error:
            update_demo_session_status(demo_session_id, 'failed')
            logger.error(f"Demo graph execution failed: {graph_error}")
            return jsonify({
                'success': False,
                'error': f'Processing failed: {str(graph_error)}'
            }), 500
        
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
    
    Args:
        demo_session_id: UUID of the demo session
    
    Returns:
        JSON with session status and metadata
    """
    try:
        session = get_demo_session(demo_session_id)
        
        if not session:
            return jsonify({
                'success': False,
                'error': 'Demo session not found'
            }), 404
        
        return jsonify({
            'success': True,
            'demo_session_id': demo_session_id,
            'status': session.get('status'),
            'created_at': session.get('created_at'),
            'expires_at': session.get('expires_at'),
                        'uoc_code': session.get('uoc_code'),
            'trainer_guide_path': session.get('trainer_guide_path'),
            'has_result': session.get('eapc_result_json') is not None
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
                 # Try to find the document_id via ORM service
                 mapping = get_demo_to_full_mapping(demo_session_id)
                 if mapping:
                     doc_id = mapping.get('document_id')
                     return jsonify({
                         'success': True,
                         'message': 'Demo already upgraded',
                         'document_id': doc_id,
                         'redirect_url': f"/assessment?doc_id={doc_id}"
                     }), 200
            
            return jsonify({
                'success': False,
                'error': error
            }), 400
        
        # Upgrade demo to full (creates records)
        upgrade_result = upgrade_demo_to_full(demo_session_id, user_id)
        
        if not upgrade_result:
            return jsonify({
                'success': False,
                'error': 'Failed to upgrade demo session'
            }), 500
        
        doc_id = upgrade_result.get('document_id')
        pr_id = upgrade_result.get('processing_run_id')
        
        # Prepare session for "traditional" processing flow
        flask_session['uploaded'] = {
            'trainer_guide': upgrade_result.get('trainer_guide_path'),
            'uoc': upgrade_result.get('uoc_path'),
            'uoc_code': upgrade_result.get('uoc_code'),
            'industry_context': upgrade_result.get('industry_context'),
            'document_id': doc_id,
            'processing_run_id': pr_id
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
