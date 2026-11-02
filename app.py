import uuid
import logging
import json
import os
import socket
import datetime
import asyncio
import threading
import time
import hashlib
import secrets
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, session, make_response, Response, send_file, send_from_directory, render_template_string
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.errors import RateLimitExceeded
from utils.limiter import limiter
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from dotenv import load_dotenv
load_dotenv(override=True)
from sqlalchemy import desc, func, case
from playwright.async_api import async_playwright
from database.engine import SessionLocal
from database.models import (
    DemoSession, User, BrandingProfile, Document, ProcessingRun, AgentExecution,
    AuditLog, DocumentVersion, ValidationJob, PasswordResetToken, PaymentTransaction
)
from main import graph
from utils.State import InputState
from utils.Tools import login_required
from utils.s3_service import upload_file_to_s3, get_presigned_url
from utils.user_service import (
    create_user, get_role_by_id, update_user_password, validate_email, 
    validate_password, get_user_by_email, verify_password, normalize_email,
    get_current_user_id, get_user_by_id, get_all_roles, get_organization_by_name, 
    generate_random_password, get_role_by_slug, get_all_organizations, ensure_default_organization,
    get_or_create_organization
)
from utils.token_service import (
    create_tokens, validate_access_token, refresh_access_token, 
    revoke_token_by_access_token, revoke_token_by_refresh_token, 
    validate_refresh_token, revoke_all_user_tokens
)
from utils.branding_service import create_branding_profile, list_branding_profiles, get_branding_profile
from utils.persistence import create_agent_execution, create_document, create_processing_run, log_activity, persist_agent_output, get_combined_agent_outputs, validated_document_names
from utils.auto_rectification_service import (
    archive_source_document,
    generate_rectified_document,
    resolve_download as resolve_rectified_download,
)
from utils.deletion import delete_document_cascade
from utils.assessment_service import update_assessment_item
from utils.Node.UoC_section_extraction import extract_uoc
from modules.admin.audit_service import log_audit
from modules.credit_system.service import refund_document_credit
from utils.email_service import EmailService, app as email_app

from modules.credit_system import credit_bp, check_and_lock_credit, deduct_credit_success, mark_job_failed, get_wallet, finalize_credit_transaction
from modules.admin import admin_bp
from modules.payments import payments_bp, stripe_webhook_bp, woocommerce_webhook_bp, annual_mgr_bp
from modules.payments.stripe_service import create_checkout_session
from modules.payments.stripe_sync import get_active_plan_by_price_id
from modules.payments.woocommerce_service import sync_woocommerce_order_for_payment
from demo import demo_bp
from crm_integration.zoho_service import ZohoCRMService
from crm_integration.zoho_webhook_controller import zoho_webhook_bp
zoho_service = ZohoCRMService()
# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

def get_local_ip():
    """Discover the local IP address of the machine."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def get_base_url() -> str:
    """
    Return the public base URL used when building absolute links (e.g. in emails).
    Prefers APP_BASE_URL from .env — must be an HTTPS production domain with no trailing slash.
    Falls back to request.host_url (stripped) when running locally without the env var.
    """
    configured = os.environ.get('APP_BASE_URL', '').strip().rstrip('/')
    if configured:
        return configured

    forwarded_proto = (request.headers.get('X-Forwarded-Proto') or '').split(',', 1)[0].strip()
    forwarded_host = (request.headers.get('X-Forwarded-Host') or '').split(',', 1)[0].strip()
    if forwarded_proto and forwarded_host:
        return f"{forwarded_proto}://{forwarded_host}".rstrip('/')

    if request.is_secure:
        return request.host_url.rstrip('/').replace('http://', 'https://', 1)

    return request.host_url.rstrip('/')


def _utc_now():
    return datetime.datetime.now(datetime.timezone.utc)


def _normalize_utc(value):
    if value and getattr(value, "tzinfo", None) is None:
        return value.replace(tzinfo=datetime.timezone.utc)
    return value


def _hash_reset_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_password_reset_url_for_user(user_id, expiry_hours=24):
    """
    Generate a secure PasswordResetToken record for a user and return the full reset_url.
    Default expiry is 24 hours.
    """
    try:
        raw_token = secrets.token_urlsafe(48)
        token_hash = _hash_reset_token(raw_token)
        expires_at = _utc_now() + datetime.timedelta(hours=expiry_hours)
        reset_url = f"{get_base_url()}/reset-password/{raw_token}"

        db_session = SessionLocal()
        try:
            user_uuid = uuid.UUID(str(user_id))
            # Invalidate previous unused reset tokens for this user
            db_session.query(PasswordResetToken).filter(
                PasswordResetToken.user_id == user_uuid,
                PasswordResetToken.used_at.is_(None)
            ).update(
                {PasswordResetToken.used_at: _utc_now()},
                synchronize_session=False
            )

            req_ip = request.remote_addr if request else None
            req_ua = request.headers.get('User-Agent') if request else None

            db_session.add(PasswordResetToken(
                user_id=user_uuid,
                token_hash=token_hash,
                expires_at=expires_at,
                ip_address=req_ip,
                user_agent=req_ua
            ))
            db_session.commit()
            return reset_url
        except Exception as e:
            db_session.rollback()
            logging.error(f"Error persisting PasswordResetToken for user {user_id}: {e}")
            return None
        finally:
            db_session.close()
    except Exception as e:
        logging.error(f"Error generating password reset token for user {user_id}: {e}")
        return None



# Flask Setup
app = Flask(__name__, template_folder='Templeats', static_folder='static', static_url_path='/static')
app.secret_key = os.environ.get("SESSION_SECRET") or os.environ.get("JWT_SECRET_KEY") or "dev-secret-key-change-in-production"

# Register Blueprints
app.register_blueprint(credit_bp, url_prefix='/api/credits')
app.register_blueprint(demo_bp, url_prefix='/free-validation')
app.register_blueprint(admin_bp)  # Admin blueprint (includes /admin prefix)
app.register_blueprint(payments_bp, url_prefix='/api/payments')  # Stripe checkout
app.register_blueprint(stripe_webhook_bp)  # Stripe webhook receiver (/stripe/webhook)
app.register_blueprint(woocommerce_webhook_bp)  # WooCommerce order webhook receiver (/woocommerce/webhook)
app.register_blueprint(annual_mgr_bp)     # Annual subscription monthly credit manager
app.register_blueprint(zoho_webhook_bp)

# CORS Configuration
allowed_origins = os.environ.get("ALLOWED_ORIGINS", "").split(",")
allowed_origins = [o.strip() for o in allowed_origins if o.strip()]

if not allowed_origins:
    local_ip = get_local_ip()
    allowed_origins = [
        f"http://{local_ip}:3000",
        f"http://{local_ip}:5000",
        "http://localhost:3000",
        "http://127.0.0.1:3000"
    ]

CORS(
    app,
    origins=allowed_origins,
    supports_credentials=True
)

app.config['RATELIMIT_HEADERS_ENABLED'] = True


@app.route('/api/admin/login', methods=['POST'])
def api_admin_login():
    """Login endpoint for Swagger/API clients. Returns an admin access token."""
    try:
        data = request.get_json(silent=True) or {}
        email = data.get('email', '').strip().lower()
        password = data.get('password', '')

        if not email or not password:
            return jsonify({'error': 'Email and password are required'}), 400

        is_valid, user_data = verify_password(email, password)
        if not is_valid:
            return jsonify({'error': 'Invalid credentials'}), 401

        if user_data.get('status') != 'active':
            return jsonify({'error': 'User account is inactive'}), 403

        role = get_role_by_id(user_data.get('role_id'))
        role_slug = role.get('slug') if role else None
        if not role_slug or role_slug.lower() not in ['admin', 'administrator', 'super_admin']:
            return jsonify({'error': 'Admin access required'}), 403

        token_user_data = {
            'id': str(user_data['id']),
            'email': user_data['email'],
            'role': role_slug,
            'first_name': user_data.get('first_name'),
            'last_name': user_data.get('last_name')
        }

        access_token, refresh_token, token_info = create_tokens(
            user_id=str(user_data['id']),
            user_data=token_user_data,
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )

        expires = datetime.datetime.utcnow() + datetime.timedelta(minutes=43800)
        refresh_expires = datetime.datetime.utcnow() + datetime.timedelta(days=7)

        response = jsonify({
            'success': True,
            'message': 'Admin login successful',
            'access_token': access_token,
            'refresh_token': refresh_token,
            'token_type': 'Bearer',
            'expires_at': token_info.get('expires_at'),
            'user': {
                'id': str(user_data['id']),
                'email': user_data['email'],
                'role': role_slug,
            }
        })
        response.set_cookie(
            key='access_token',
            value=access_token,
            httponly=True,
            secure=request.is_secure,
            samesite='Lax',
            expires=expires
        )
        response.set_cookie(
            key='refresh_token',
            value=refresh_token,
            httponly=True,
            secure=request.is_secure,
            samesite='Lax',
            expires=refresh_expires
        )

        log_audit(
            user_id=str(user_data['id']),
            action_type='ADMIN_API_LOGIN',
            description='Admin logged in through API',
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )

        return response, 200
    except Exception as e:
        logging.error(f"Admin API login error: {str(e)}")
        return jsonify({'error': 'An error occurred during admin login'}), 500


@app.route('/api/swagger.json', methods=['GET'])
def swagger_json():
    """OpenAPI spec for the public/admin JSON endpoints exposed in Swagger UI."""
    return jsonify({
        "openapi": "3.0.3",
        "info": {
            "title": "RTO OCR Validation API",
            "version": "1.0.0",
        },
        "servers": [
            {"url": "/"}
        ],
        "components": {
            "securitySchemes": {
                "bearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                    "bearerFormat": "JWT",
                },
                "cookieAuth": {
                    "type": "apiKey",
                    "in": "cookie",
                    "name": "access_token",
                }
            },
            "schemas": {
                "AdminLoginRequest": {
                    "type": "object",
                    "required": ["email", "password"],
                    "properties": {
                        "email": {
                            "type": "string",
                            "format": "email"
                        },
                        "password": {
                            "type": "string",
                            "format": "password"
                        }
                    }
                },
                "AdminLoginResponse": {
                    "type": "object",
                    "properties": {
                        "success": {"type": "boolean"},
                        "message": {"type": "string"},
                        "access_token": {"type": "string"},
                        "refresh_token": {"type": "string"},
                        "token_type": {"type": "string"},
                        "expires_at": {"type": "string"},
                        "user": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "string"},
                                "email": {"type": "string"},
                                "role": {"type": "string"}
                            }
                        }
                    }
                },
                "AddCreditsRequest": {
                    "type": "object",
                    "required": ["email", "credits"],
                    "properties": {
                        "email": {
                            "type": "string",
                            "format": "email",
                            "description": "Target user's email. The API checks this email exists before adding credits."
                        },
                        "credits": {
                            "type": "integer",
                            "minimum": 1,
                            "default": 1,
                            "description": "Number of credits to add."
                        },
                        "reason": {
                            "type": "string",
                            "default": "ADMIN_CREDIT_ADD"
                        }
                    }
                },
                "AddCreditsResponse": {
                    "type": "object",
                    "properties": {
                        "success": {"type": "boolean"},
                        "message": {"type": "string"},
                        "credits_added": {"type": "integer"},
                        "user": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "string"},
                                "email": {"type": "string"}
                            }
                        },
                        "wallet": {"type": "object"}
                    }
                },
                "ErrorResponse": {
                    "type": "object",
                    "properties": {
                        "error": {"type": "string"}
                    }
                }
            }
        },
        "paths": {
            "/api/admin/login": {
                "post": {
                    "tags": ["Admin Auth"],
                    "summary": "Admin login and token generation",
                    "description": "Logs in an admin, administrator, or super_admin user. Copy the access_token and click Authorize, then enter it as the Bearer token.",
                    "requestBody": {
                        "required": True,
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/AdminLoginRequest"},
                                "example": {
                                    "email": "admin@example.com",
                                    "password": "your-password"
                                }
                            }
                        }
                    },
                    "responses": {
                        "200": {
                            "description": "Admin login successful",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/AdminLoginResponse"}
                                }
                            }
                        },
                        "400": {
                            "description": "Invalid request",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/ErrorResponse"}
                                }
                            }
                        },
                        "401": {
                            "description": "Invalid credentials",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/ErrorResponse"}
                                }
                            }
                        },
                        "403": {
                            "description": "Admin access required or inactive account",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/ErrorResponse"}
                                }
                            }
                        }
                    }
                }
            },
            "/api/credits/add": {
                "post": {
                    "tags": ["Credits"],
                    "summary": "Add credits to a user by email",
                    "description": "Public endpoint for Swagger/API use. No authentication is required. The API validates that the email exists in the database before adding credits.",
                    "security": [],
                    "parameters": [
                        {
                            "name": "email",
                            "in": "query",
                            "required": True,
                            "description": "Target user's email. Must already exist in the database.",
                            "schema": {
                                "type": "string",
                                "format": "email",
                                "example": "user@example.com"
                            }
                        },
                        {
                            "name": "credits",
                            "in": "query",
                            "required": True,
                            "description": "Number of credits to add.",
                            "schema": {
                                "type": "integer",
                                "minimum": 1,
                                "default": 1,
                                "example": 5
                            }
                        },
                        {
                            "name": "reason",
                            "in": "query",
                            "required": False,
                            "description": "Reason stored in the credit ledger.",
                            "schema": {
                                "type": "string",
                                "default": "ADMIN_CREDIT_ADD",
                                "example": "ADMIN_CREDIT_ADD"
                            }
                        }
                    ],
                    "responses": {
                        "200": {
                            "description": "Credits added successfully",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/AddCreditsResponse"}
                                }
                            }
                        },
                        "400": {
                            "description": "Invalid request",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/ErrorResponse"}
                                }
                            }
                        },
                        "404": {
                            "description": "User not found",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/ErrorResponse"}
                                }
                            }
                        }
                    }
                }
            }
        }
    })


@app.route('/api/docs', methods=['GET'])
def swagger_ui():
    """Swagger UI for local API testing."""
    return render_template_string("""
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>RTO OCR Validation API Docs</title>
  <link rel="stylesheet" href="https://unpkg.com/swagger-ui-dist@5/swagger-ui.css">
</head>
<body>
  <div id="swagger-ui"></div>
  <script src="https://unpkg.com/swagger-ui-dist@5/swagger-ui-bundle.js"></script>
  <script>
    window.onload = function () {
      window.ui = SwaggerUIBundle({
        url: "/api/swagger.json",
        dom_id: "#swagger-ui",
        presets: [SwaggerUIBundle.presets.apis],
        requestInterceptor: function (request) {
          request.credentials = "include";
          return request;
        }
      });
    };
  </script>
</body>
</html>
    """)

def get_client_ip():
    from utils.limiter import get_client_ip as utils_get_client_ip
    return utils_get_client_ip()

def is_api_request(): 
    ct = (request.headers.get("Content-Type") or "")
    accept = (request.headers.get("Accept") or "")
    return (
        request.is_json
        or "application/json" in accept
        or "multipart/form-data" in ct
        or request.headers.get("X-Requested-With") == "XMLHttpRequest"
    )

# limiter = Limiter(
#     key_func=get_client_ip,
#     default_limits=["10 per day", "5 per hour"]
# )

limiter.init_app(app)

@app.errorhandler(RateLimitExceeded)
def rate_limit_handler(e):
    if is_api_request():
        return jsonify({"error": "Too many requests. Please try again later."}), 429
    flash("Too many requests. Please wait a few minutes and try again.", "error")
    return redirect(url_for("login")), 429

# Upload Config
UPLOAD_FOLDER = 'uploads'
ALLOWED_EXTENSIONS = {'pdf', 'docx', 'doc'}
MAX_CONTENT_LENGTH = 200 * 1024 * 1024  # 16MB


app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = MAX_CONTENT_LENGTH
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


@app.route('/uploads/<path:filename>')
@login_required
def uploaded_file(user_email, filename):
    """Serve authenticated uploaded files such as invoice payment receipts."""
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

@app.before_request
def capture_origin_source():
    """Capture attribution from URL and store in session."""
    source = request.args.get('source')
    if source:
        session['origin_source'] = source
    elif 'origin_source' not in session:
        session['origin_source'] = 'direct'

    for key in ('utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'utm_term'):
        value = request.args.get(key)
        if value:
            session[key] = value.strip()


def get_session_utm_fields():
    return {
        'utm_source': session.get('utm_source'),
        'utm_medium': session.get('utm_medium'),
        'utm_campaign': session.get('utm_campaign'),
        'utm_content': session.get('utm_content'),
        'utm_term': session.get('utm_term'),
    }

# Stores error messages for background jobs that fail (job_id str -> error str)
_background_job_errors = {}

# Run database migrations automatically on startup
try:
    from migrations.migrate import MigrationRunner
    migration_runner = MigrationRunner()
    if migration_runner.run_migrations():
        logging.info("Database migrations completed successfully")
    else:
        logging.warning("Some database migrations may have failed. Check logs for details.")
except Exception as e:
    logging.error(f"Error running database migrations: {str(e)}")


# ---------------------------Sync Stripe products/prices on startup---------------------------

try:
    from modules.payments.stripe_sync import sync_stripe_products
    logging.info("Syncing Stripe products/prices...")
    stats = sync_stripe_products()
    logging.info(f"Stripe sync completed: {stats}")
except Exception as e:
    logging.error(f"Error syncing Stripe products on startup: {str(e)}")

# ---------------------------Auto-create any new DB tables on startup--------------------------
# checkfirst=True means existing tables are never dropped or altered — only missing ones are
# created. This prevents the "table does not exist" class of bugs when new models are added.
# try:
#     from database.engine import engine as _db_engine
#     from database.models import Base as _Base
#     _Base.metadata.create_all(_db_engine, checkfirst=True)
#     logging.info("DB auto-migration: all tables verified / created.")
# except Exception as e:
#     logging.error(f"DB auto-migration failed (non-fatal): {e}")

    
JSON_FILE = "combined.json"
COMPLIANCE_VALIDATOR = os.path.join("TempData", "compliance_validator_output.json")
MAPPING_FILE = os.path.join("TempData", "mapping_agent.json")

# Helpers
def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

# Accept image file extensions for logo/branding uploads
def allowed_image_file(filename):
    image_ext = {'png', 'jpg', 'jpeg', 'gif', 'svg'}
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in image_ext


# Artificial delay (seconds) before processing completes.
APP_PROCESSING_DELAY_SECONDS = int(os.environ.get('APP_PROCESSING_DELAY_SECONDS', 600))

def _run_graph_background(flask_app, uploaded_data, job_id, input_state, ip_address=None, user_agent=None):
    """Run graph.invoke in a background thread and finalize the credit transaction."""
    pr_id = uploaded_data.get("processing_run_id") if isinstance(uploaded_data, dict) else None
    with flask_app.app_context():
        start_time = time.monotonic()
        logging.info(f"Background: Job {job_id} started. Delay window: {APP_PROCESSING_DELAY_SECONDS}s.")
        try:
            result = graph.invoke(input_state)
            graph_ok = bool(result) and bool(result.get('vector_store_id')) and result.get('status') != 'error'
            if not graph_ok:
                logging.error(
                    "Background: Graph failed for job %s — vector_store_id missing or pipeline error: %s",
                    job_id,
                    (result or {}).get('error'),
                )

            # Update document metadata from graph output
            uoc_title = result.get("uoc_title")
            uoc_code_extracted = result.get("uoc_code")

            if uoc_title or uoc_code_extracted:
                session_db = SessionLocal()
                try:
                    doc = None
                    if uploaded_data.get("document_id"):
                        doc = session_db.query(Document).filter(
                            Document.id == uuid.UUID(uploaded_data["document_id"])
                        ).first()

                    if uoc_title and doc:
                        doc.unit_title = uoc_title
                        logging.info(f"Background: Updated unit_title for document {doc.id}")

                    uoc_file_was_uploaded = bool(uploaded_data.get('uoc'))
                    manual_uoc_code = uploaded_data.get('uoc_code')
                    if uoc_code_extracted and (uoc_file_was_uploaded or not manual_uoc_code) and doc:
                        doc.uoc_code = uoc_code_extracted
                        existing_version = session_db.query(DocumentVersion).filter(
                            DocumentVersion.document_id == doc.id
                        ).first()

                        max_version = session_db.query(func.max(DocumentVersion.report_version))\
                            .join(Document, DocumentVersion.document_id == Document.id)\
                            .filter(
                                Document.uploaded_by == doc.uploaded_by,
                                Document.uoc_code == uoc_code_extracted,
                                Document.id != doc.id
                            ).scalar()

                        target_version = (max_version + 1) if max_version is not None else 1

                        if existing_version:
                            existing_version.report_version = target_version
                        else:
                            session_db.add(DocumentVersion(
                                document_id=doc.id,
                                report_version=target_version,
                                is_latest=True
                            ))

                        sibling_doc_ids_sq = session_db.query(Document.id).filter(
                            Document.uploaded_by == doc.uploaded_by,
                            func.upper(Document.uoc_code) == func.upper(uoc_code_extracted),
                            Document.id != doc.id
                        ).subquery()
                        session_db.query(DocumentVersion).filter(
                            DocumentVersion.document_id.in_(sibling_doc_ids_sq)
                        ).update({DocumentVersion.is_latest: False}, synchronize_session=False)

                        logging.info(f"Background: Updated uoc_code for document {doc.id}, version {target_version}")

                    uoc_extraction = result.get("extracted_uoc_json_output")
                    if uoc_extraction and doc:
                        doc.uoc_extraction = uoc_extraction

                    if doc:
                        session_db.commit()
                except Exception as e:
                    session_db.rollback()
                    logging.error(f"Background: Failed to update document metadata: {e}")
                finally:
                    session_db.close()

            # Pre-generate PDF (While waiting)
            pdf_bytes = None
            uoc_code = "Unknown_UOC"
            try:
                from utils.pdf_generator import generate_full_pdf
                from utils.persistence import get_combined_agent_outputs
                
                pr_id = uploaded_data.get("processing_run_id")
                results_for_pdf = get_combined_agent_outputs(pr_id)
                
                uoc_code = uoc_code_extracted if 'uoc_code_extracted' in locals() and uoc_code_extracted else uploaded_data.get("uoc_code")
                if not uoc_code:
                    uoc_code = "Unknown_UOC"

                # Give the template the document's validator details instead of
                # leaving the header fields to fall back to "--".
                document_meta = {}
                meta_session = SessionLocal()
                try:
                    meta_doc = meta_session.query(Document).filter(
                        Document.id == uuid.UUID(str(uploaded_data.get("document_id")))
                    ).first() if uploaded_data.get("document_id") else None
                    if meta_doc:
                        document_meta = {
                            "document_name": results_for_pdf.get("documents_validated") or meta_doc.document_name,
                            "validator_info": meta_doc.validator_info or [],
                        }
                except Exception as meta_ex:
                    logging.warning(f"Background: Could not load document meta for PDF: {meta_ex}")
                finally:
                    meta_session.close()

                pdf_bytes = asyncio.run(
                    generate_full_pdf(flask_app, results_for_pdf, uoc_code, document_meta)
                )
                logging.info(f"Background: PDF generated successfully ({len(pdf_bytes)} bytes).")
            except Exception as pdf_ex:
                logging.error(f"Background: Error pre-generating PDF (will send email without attachment): {pdf_ex}")

            # Finalize credit transaction and update status immediately so polling endpoint (/job_status) redirects user
            finalize_credit_transaction(job_id, success=graph_ok, ip_address=ip_address, user_agent=user_agent)
            if graph_ok:
                logging.info(f"Background: Job {job_id} completed successfully.")
            else:
                logging.warning(f"Background: Job {job_id} finished with pipeline errors.")

            # Update ProcessingRun status and completed_at
            if pr_id:
                db_pr_sess = SessionLocal()
                try:
                    pr_obj = db_pr_sess.query(ProcessingRun).filter(ProcessingRun.id == uuid.UUID(str(pr_id))).first()
                    if pr_obj:
                        pr_obj.status = 'completed' if graph_ok else 'failed'
                        pr_obj.completed_at = datetime.datetime.now(datetime.timezone.utc)
                        db_pr_sess.commit()
                except Exception as pr_err:
                    db_pr_sess.rollback()
                    logging.error(f"Background: Error updating processing run status for {pr_id}: {pr_err}")
                finally:
                    db_pr_sess.close()

            # Configurable wait window — enforced for delay if needed
            elapsed = time.monotonic() - start_time
            remaining = APP_PROCESSING_DELAY_SECONDS - elapsed
            if remaining > 0:
                logging.info(f"Background: Agents and PDF done in {elapsed:.0f}s. Holding for {remaining:.0f}s more ({APP_PROCESSING_DELAY_SECONDS}s window).")
                time.sleep(remaining)
            else:
                logging.info(f"Background: Processing took {elapsed:.0f}s which exceeded the {APP_PROCESSING_DELAY_SECONDS}s window — no additional wait needed.")

            # Sync to Zoho CRM after validation success (Async)
            try:
                user_id = uploaded_data.get("user_id")
                if user_id:
                    zoho_service.sync_in_background(str(user_id))
            except Exception as ze:
                logging.error(f"Failed to trigger Zoho background sync: {ze}")

            # Get user info and send email with assessment report
            user_id = uploaded_data.get("user_id")
            request_host_url = uploaded_data.get("request_host_url") or os.environ.get("BASE_URL", "http://localhost:5000")
            doc_id = uploaded_data.get("document_id")
            
            logging.info(f"Background: Checking email requirements. user_id={user_id}, host={request_host_url}, doc={doc_id}")
            if user_id and doc_id:
                try:
                    user_data = get_user_by_id(user_id)
                    if user_data and user_data.get("email"):
                        from utils.email_service import EmailService, app as email_app, BCC_ADDRESS

                        is_rectification = input_state.get('is_rectification', False) if isinstance(input_state, dict) else getattr(input_state, 'is_rectification', False)
                        
                        assessment_url = f"{request_host_url.rstrip('/')}/assessment?doc_id={doc_id}"
                        report_type = "Rectification" if is_rectification else "Validation"
                        subject = f"Your Assessment {report_type} Report is Ready"
                        first_name = user_data.get('first_name') or "User"
                        
                        body = (
                            f"Hello {first_name},\n\n"
                            f"Your assessment {report_type.lower()} report has been successfully generated.\n\n"
                            f"You can view your detailed interactive results by clicking the link below:\n"
                            f"{assessment_url}\n\n"
                            f"We have also attached a PDF report for your reference.\n\n"
                            f"Thank you,\n"
                            f"Validation360 Team"
                        )
                        
                        current_date = datetime.datetime.now(datetime.timezone.utc).strftime("%d %b %Y")
                        user_email = user_data['email']
                        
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
              Your Validation360 {report_type.lower()} report is ready — {uoc_code}
            </td>
          </tr>

          <!-- Body -->
          <tr>
            <td style="padding:30px; color:#333333; font-size:15px; line-height:1.5;">
              <p style="margin-top:0;">Hi {first_name},</p>

              <p>
                The {report_type.lower()} report for <strong>{uoc_code}</strong> is ready. View your detailed interactive results using the link below, or open the PDF attached to this email.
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
                      <strong style="font-size:14px; text-decoration:underline;">Assessment_Report_{uoc_code}.pdf</strong><br>
                      <span style="font-size:12px; color:#666;">Check your email attachments or click here to view online</span>
                    </a>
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
                        
                        if pdf_bytes:
                            # Send with PDF attachment
                            success, message = EmailService.send_email_with_attachment(
                                email_app, subject, [user_data['email']], body,
                                attachment_data=pdf_bytes,
                                attachment_filename=f"Assessment_Report_{uoc_code}.pdf",
                                attachment_content_type="application/pdf",
                                html_body=html_body,
                                bcc=[BCC_ADDRESS]
                            )
                        else:
                            # PDF generation failed — send email with link only (no attachment)
                            logging.warning(f"Background: pdf_bytes is None, sending email without PDF attachment.")
                            success, message = EmailService.send_text_email(
                                email_app, subject, [user_data['email']], body,
                                bcc=[BCC_ADDRESS]
                            )
                        # Save email status to DB (ProcessingRun & ValidationJob)
                        db_email_sess = SessionLocal()
                        try:
                            now_utc = datetime.datetime.now(datetime.timezone.utc)
                            if pr_id:
                                pr_obj = db_email_sess.query(ProcessingRun).filter(ProcessingRun.id == uuid.UUID(str(pr_id))).first()
                                if pr_obj:
                                    pr_obj.is_email_sent = bool(success)
                                    pr_obj.email_status = 'SENT' if success else 'FAILED'
                                    pr_obj.email_sent_at = now_utc
                                    pr_obj.email_error = None if success else str(message)
                            if job_id:
                                vj_obj = db_email_sess.query(ValidationJob).filter(ValidationJob.id == uuid.UUID(str(job_id))).first()
                                if vj_obj:
                                    vj_obj.is_email_sent = bool(success)
                                    vj_obj.email_status = 'SENT' if success else 'FAILED'
                                    vj_obj.email_sent_at = now_utc
                                    vj_obj.email_error = None if success else str(message)
                            db_email_sess.commit()
                        except Exception as db_email_err:
                            db_email_sess.rollback()
                            logging.error(f"Background: Error updating email status in DB for job {job_id}: {db_email_err}")
                        finally:
                            db_email_sess.close()

                        if success:
                            logging.info(f"Background: Assessment report emailed successfully to {user_data['email']} (pdf_attached={bool(pdf_bytes)}).")
                        else:
                            logging.error(f"Background: Assessment report email failed for {user_data['email']}: {message}")
                except Exception as email_ex:
                    logging.error(f"Background: Error sending assessment report email: {email_ex}")
                    db_email_sess = SessionLocal()
                    try:
                        now_utc = datetime.datetime.now(datetime.timezone.utc)
                        if pr_id:
                            pr_obj = db_email_sess.query(ProcessingRun).filter(ProcessingRun.id == uuid.UUID(str(pr_id))).first()
                            if pr_obj:
                                pr_obj.is_email_sent = False
                                pr_obj.email_status = 'FAILED'
                                pr_obj.email_sent_at = now_utc
                                pr_obj.email_error = str(email_ex)
                        if job_id:
                            vj_obj = db_email_sess.query(ValidationJob).filter(ValidationJob.id == uuid.UUID(str(job_id))).first()
                            if vj_obj:
                                vj_obj.is_email_sent = False
                                vj_obj.email_status = 'FAILED'
                                vj_obj.email_sent_at = now_utc
                                vj_obj.email_error = str(email_ex)
                        db_email_sess.commit()
                    except Exception as db_email_err:
                        db_email_sess.rollback()
                    finally:
                        db_email_sess.close()

            # Clean up uploaded files
            tg_paths = uploaded_data.get('trainer_guide', [])
            if isinstance(tg_paths, list):
                for p in tg_paths:
                    try:
                        if p and os.path.exists(p):
                            os.remove(p)
                    except Exception as e:
                        logging.warning(f"Background: Failed to remove file {p}: {e}")
            for key in ('uoc',):
                p = uploaded_data.get(key)
                if p and isinstance(p, str):
                    try:
                        if os.path.exists(p):
                            os.remove(p)
                    except Exception as e:
                        logging.warning(f"Background: Failed to remove file {p}: {e}")

        except Exception as e:
            import traceback
            logging.error(f"Background: Graph execution failed for job {job_id}: {e}\n{traceback.format_exc()}")

            try:
                elapsed = time.monotonic() - start_time
                remaining = APP_PROCESSING_DELAY_SECONDS - elapsed
                if remaining > 0:
                    logging.info(f"Background: Job failed early at {elapsed:.0f}s. Holding for {remaining:.0f}s before marking as failed.")
                    time.sleep(remaining)
            except Exception:
                pass
            finalize_credit_transaction(job_id, success=False, error_message=str(e), ip_address=ip_address, user_agent=user_agent)
            _background_job_errors[str(job_id)] = str(e)


# Routes
@app.route('/')
def index():
    access_token = request.cookies.get('access_token')
    if access_token:
        is_valid, payload, error = validate_access_token(access_token)
        if is_valid:
            role = payload.get('role', '').lower() if payload.get('role') else None
            
            if role in ['admin', 'administrator', 'super_admin']:
                return redirect(url_for('admin.admin_dashboard'))
            else:
                return redirect(url_for('dashboard'))
        else:
            refresh_token = request.cookies.get('refresh_token')
            if refresh_token:
                pass
            flash("Session expired. Please login again.", "error")

    return redirect(url_for('login'))


@app.route('/login', methods=['GET', 'POST'])
# @limiter.limit("5 per minute; 10 per hour", methods=['POST'])
def login():
    if request.method == 'GET':
        redirect_to = request.args.get('redirect_to')
        email_param = normalize_email(request.args.get('email', ''))
        stripe_price_id = request.args.get('stripe_price_id')
        stripe_product_id = request.args.get('stripe_product_id')
        campaign_param = request.args.get('campaign') or request.args.get('utm_campaign')
        promo_code_param = request.args.get('promo_code') or request.args.get('promotion_code')

        if redirect_to == 'checkout' and email_param and stripe_price_id and stripe_product_id:
            try:
                # 1. Check if user exists
                user_data = get_user_by_email(email_param)
                new_user_created = False
                password = None
                
                is_promo_flag = bool(campaign_param or promo_code_param)
                if not user_data:
                    # 2. Create user
                    password = generate_random_password()
                    role = get_role_by_slug('user')
                    org = ensure_default_organization()
                    
                    success, user_data, error = create_user(
                        email=email_param,
                        password=password,
                        role_id=role['id'] if role else None,
                        first_name=email_param,
                        last_name='',
                        organization_id=org['id'] if org else None,
                        origin_source='wordpress',
                        is_promo_user=is_promo_flag,
                        **get_session_utm_fields()
                    )
                    if success:
                        new_user_created = True
                        logging.info(f"Auto-created user {email_param} from WordPress redirect (is_promo_user={is_promo_flag})")
                    else:
                        logging.error(f"Auto-registration failed for {email_param}: {error}")
                        flash(f"Auto-registration failed: {error}", "error")
                        return render_template('login.html')
                else:
                    db_sess = SessionLocal()
                    try:
                        u_db = db_sess.query(User).filter(User.id == uuid.UUID(str(user_data['id']))).first()
                        if u_db:
                            if is_promo_flag:
                                u_db.is_promo_user = True
                            fn = (user_data.get('first_name') or '').strip().lower()
                            ln = (user_data.get('last_name') or '').strip().lower()
                            if fn in ['wordpress', 'wordpress user'] or f"{fn} {ln}".strip() in ['wordpress user', 'wordpress']:
                                u_db.first_name = user_data['email']
                                u_db.last_name = ''
                                user_data['first_name'] = user_data['email']
                                user_data['last_name'] = ''
                            db_sess.commit()
                            user_data['is_promo_user'] = u_db.is_promo_user
                    except Exception as ex_db:
                        db_sess.rollback()
                    finally:
                        db_sess.close()

                # 3. Store password metadata for post-payment welcome email (do NOT send email yet)
                extra_metadata = None
                if new_user_created and password:
                    extra_metadata = {
                        "new_user_created": "true",
                        "initial_password": password
                    }
                    logging.info(f"Deferring welcome email for new user {email_param} until payment completion.")

                # 4. Log user in (tokens/cookies)
                role = get_role_by_id(user_data.get('role_id'))
                role_slug = role.get('slug') if role else None

                token_user_data = {
                    'id': str(user_data['id']),
                    'email': user_data['email'],
                    'role': role_slug,
                    'first_name': user_data.get('first_name'),
                    'last_name': user_data.get('last_name')
                }

                access_token, refresh_token, token_info = create_tokens(
                    user_id=str(user_data['id']),
                    user_data=token_user_data,
                    ip_address=request.remote_addr,
                    user_agent=request.headers.get('User-Agent')
                )

                # 5. Create Payment Session
                plan = get_active_plan_by_price_id(stripe_price_id)
                logging.info(f"Bypass: Initial plan lookup by price ID '{stripe_price_id}' result: {plan is not None}")
                
                # Fallback to product ID if price ID lookup failed
                if not plan and stripe_product_id:
                    from modules.payments.stripe_sync import get_active_plan_by_product_id
                    plan = get_active_plan_by_product_id(stripe_product_id)
                    if plan:
                        logging.info(f"Bypass: Found plan via fallback product ID '{stripe_product_id}' (Price: {plan.get('stripe_price_id')})")
                    else:
                        logging.warning(f"Bypass: No plan found for product ID '{stripe_product_id}'")

                if not plan:
                    logging.warning(f"Bypass: Final plan lookup failed for price '{stripe_price_id}' and product '{stripe_product_id}'")
                    flash("Requested payment plan not found. Please select a plan from the dashboard.", "warning")
                    response = redirect(url_for('dashboard'))
                else:
                    db = SessionLocal()
                    try:
                        payment = PaymentTransaction(
                            user_id=user_data['id'],
                            package_id=plan["stripe_price_id"],
                            credits=plan["credits"],
                            amount_total=plan["price_cents"],
                            currency=plan["currency"],
                            status="pending",
                            ip_address=request.remote_addr,
                        )
                        db.add(payment)
                        db.commit()
                        db.refresh(payment)
                        payment_id = str(payment.id)
                        
                        success_url = get_base_url() + "/profile-page?payment=success" + "&session_id={CHECKOUT_SESSION_ID}"
                        cancel_url = get_base_url() + "/profile-page?payment=cancel" + "&session_id={CHECKOUT_SESSION_ID}"

                        default_promo_code = os.getenv("STRIPE_DEFAULT_PROMO_CODE", "Zw4qnGdY").strip()
                        
                        def _get_discount_payload(code_str):
                            if not code_str:
                                return None
                            code_str = code_str.strip()
                            if code_str.startswith("promo_"):
                                return [{"promotion_code": code_str}]
                            return [{"coupon": code_str}]

                        discounts = None
                        if promo_code_param:
                            discounts = _get_discount_payload(promo_code_param)
                            logging.info(f"Bypass: Strictly applying promo/coupon parameter '{promo_code_param}' from URL")
                        else:
                            logging.info("Bypass: No promo code parameter in URL — strictly proceeding without discount.")

                        result = create_checkout_session(
                            user_id=str(user_data['id']),
                            user_email=user_data['email'],
                            stripe_customer_id=user_data.get('stripe_customer_id'),
                            plan=plan,
                            payment_id=payment_id,
                            success_url=success_url,
                            cancel_url=cancel_url,
                            discounts=discounts,
                            extra_metadata=extra_metadata,
                        )

                        if result and result.get('checkout_url'):
                            # Update transaction with session ID
                            payment.stripe_session_id = result.get("stripe_session_id")
                            payment.checkout_session_url = result.get("checkout_url")
                            payment.stripe_customer_id = result.get("stripe_customer_id")
                            payment.expires_at = result.get("expires_at")
                            db.commit()

                            # WooCommerce sync
                            try:
                                sync_woocommerce_order_for_payment(payment_id, target_status="pending")
                            except Exception as wc_err:
                                logging.warning(f"Bypass: WooCommerce sync failed: {wc_err}")

                            logging.info(f"Bypass: Successfully created Stripe session. Redirecting to: {result['checkout_url']}")
                            response = redirect(result['checkout_url'])
                        else:
                            logging.error(f"Bypass: Stripe session creation failed for {email_param}. Result: {result}")
                            flash("Failed to initiate payment session. Please try again.", "error")
                            response = redirect(url_for('dashboard'))
                    except Exception as e:
                        logging.error(f"Bypass checkout session error: {e}")
                        db.rollback()
                        response = redirect(url_for('dashboard'))
                    finally:
                        db.close()

                # Set cookies and return
                expires = datetime.datetime.utcnow() + datetime.timedelta(minutes=43800)
                refresh_expires = datetime.datetime.utcnow() + datetime.timedelta(days=7)
                
                # Determine secure flag (False for localhost/HTTP)
                is_secure = request.is_secure and not (request.host.startswith('localhost') or request.host.startswith('127.0.0.1'))
                
                response.set_cookie(key='access_token', value=access_token, httponly=True, secure=is_secure, samesite='Lax', expires=expires)
                response.set_cookie(key='refresh_token', value=refresh_token, httponly=True, secure=is_secure, samesite='Lax', expires=refresh_expires)
                
                logging.info(f"Bypass: Cookies set for user {user_data['email']} (is_secure={is_secure})")
                
                log_audit(
                    user_id=str(user_data['id']),
                    action_type='BYPASS_LOGIN_CHECKOUT',
                    description=f'User auto-logged in and redirected to checkout via WordPress source',
                    ip_address=request.remote_addr,
                    user_agent=request.headers.get('User-Agent')
                )
                
                return response

            except Exception as e:
                logging.error(f"Error in WordPress checkout bypass: {str(e)}")
                import traceback
                logging.error(traceback.format_exc())

        return render_template('login.html')

    try:
        if request.is_json:
            data = request.get_json()
            email = normalize_email(data.get('email', ''))
            password = data.get('password', '')
        else:
            email = normalize_email(request.form.get('email', ''))
            password = request.form.get('password', '')

        if not email or not password:
            return jsonify({'error': 'Email and password are required'}), 400

        is_valid, user_data = verify_password(email, password)

        if not is_valid:
            # log_audit(
            #     user_id=None,
            #     action_type='LOGIN_FAILED',
            #     description=f'Failed login attempt for email: {email}',
            #     ip_address=request.remote_addr,
            #     user_agent=request.headers.get('User-Agent')
            # )
            return jsonify({'error': 'Invalid credentials'}), 401

        if user_data.get('status') != 'active':
            return jsonify({'error': 'User account is inactive'}), 403

        # Get role information
        role = get_role_by_id(user_data.get('role_id'))
        role_slug = role.get('slug') if role else None

        token_user_data = {
            'id': str(user_data['id']),
            'email': user_data['email'],
            'role': role_slug,
            'first_name': user_data.get('first_name'),
            'last_name': user_data.get('last_name')
        }

        access_token, refresh_token, token_info = create_tokens(
            user_id=str(user_data['id']),
            user_data=token_user_data,
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )

        expires = datetime.datetime.utcnow() + datetime.timedelta(minutes=43800)  # Access token expiry
        refresh_expires = datetime.datetime.utcnow() + datetime.timedelta(days=7)  # Refresh token expiry

        redirect_url = url_for('admin.admin_dashboard') if role_slug and role_slug.lower() in ['admin', 'administrator', 'super_admin'] else url_for('dashboard')
        log_audit(
            user_id=str(user_data['id']),
            action_type='LOGIN',
            description=f'User logged in successfully',
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )

        # Sync to Zoho CRM (Async - non-blocking)
        try:
            zoho_service.sync_in_background(str(user_data['id']))
        except Exception as ze:
            logging.error(f"Failed to trigger Zoho login sync: {ze}")

        response = jsonify({
            'success': True,
            'message': 'Login successful',
            'redirect': redirect_url
        })

        response.set_cookie(
            key='access_token',
            value=access_token,
            httponly=True,
            secure=request.is_secure,
            samesite='Lax',
            expires=expires
        )

        response.set_cookie(
            key='refresh_token',
            value=refresh_token,
            httponly=True,
            secure=request.is_secure,
            samesite='Lax',
            expires=refresh_expires
        )

        return response, 200

    except Exception as e:
        logging.error(f"Login error: {str(e)}")
        import traceback
        logging.error(traceback.format_exc())
        return jsonify({'error': 'An error occurred during login'}), 500
    

@app.route('/forgot-password', methods=['POST'])
# @limiter.limit("3 per minute; 10 per hour", methods=['POST'])
def forgot_password():
    try:
        if request.is_json:
            data = request.get_json() or {}
            email = data.get('email', '').strip().lower()
        else:
            email = request.form.get('email', '').strip().lower()

        success_message = "Password reset link has been sent."

        if not email or not validate_email(email):
            return jsonify({'error': 'Please enter a valid email address'}), 400

        user = get_user_by_email(email)
        if not user:
            return jsonify({'error': 'This email does not exist'}), 404

        if user.get('status') != 'active':
            return jsonify({'error': 'User account is inactive'}), 403

        raw_token = secrets.token_urlsafe(48)
        token_hash = _hash_reset_token(raw_token)
        expiry_minutes = int(os.environ.get('PASSWORD_RESET_TOKEN_EXPIRY_MINUTES', '30'))
        expires_at = _utc_now() + datetime.timedelta(minutes=expiry_minutes)
        reset_url = f"{get_base_url()}/reset-password/{raw_token}"

        db_session = SessionLocal()
        try:
            db_user = db_session.query(User).filter(User.id == uuid.UUID(str(user['id']))).first()
            if not db_user:
                return jsonify({'error': 'This email does not exist'}), 404

            db_session.query(PasswordResetToken).filter(
                PasswordResetToken.user_id == db_user.id,
                PasswordResetToken.used_at.is_(None)
            ).update(
                {PasswordResetToken.used_at: _utc_now()},
                synchronize_session=False
            )

            db_session.add(PasswordResetToken(
                user_id=db_user.id,
                token_hash=token_hash,
                expires_at=expires_at,
                ip_address=request.remote_addr,
                user_agent=request.headers.get('User-Agent')
            ))
            db_session.commit()
        except Exception:
            db_session.rollback()
            raise
        finally:
            db_session.close()

        first_name = user.get('first_name') or "there"
        subject = "Reset your Validation360 password"
        text_body = (
            f"Hi {first_name},\n\n"
            "We received a request to reset your Validation360 password.\n\n"
            f"Open this secure link to choose a new password. It expires in {expiry_minutes} minutes:\n{reset_url}\n\n"
            "If you did not request this, you can safely ignore this email.\n\n"
            "Validation360 Team"
        )
        html_body = f"""<body style="margin:0; padding:0; background-color:#f4f6f8; font-family:Arial, sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#f4f6f8; padding:40px 0;">
    <tr>
      <td align="center">
        <table width="600" cellpadding="0" cellspacing="0" border="0" style="background-color:#ffffff; border-radius:8px; overflow:hidden; border:1px solid #e0e0e0;">
          <tr>
            <td style="background-color:#0f2c4a; color:#ffffff; padding:22px; font-size:18px; font-weight:bold;">
              Reset your Validation360 password
            </td>
          </tr>
          <tr>
            <td style="padding:30px; color:#333333; font-size:15px; line-height:1.5;">
              <p style="margin-top:0;">Hi {first_name},</p>
              <p>We received a request to reset your password. Use the secure link below to choose a new one.</p>
              <p style="margin:25px 0;">
                <a href="{reset_url}" style="background-color:#144066; color:#ffffff; padding:12px 24px; text-decoration:none; border-radius:6px; display:inline-block; font-weight:bold;">Reset password</a>
              </p>
              <p>This link expires in {expiry_minutes} minutes and can only be used once.</p>
              <p style="word-break:break-all;"><a href="{reset_url}" style="color:#144066;">{reset_url}</a></p>
              <p style="margin-bottom:0;">If you did not request this, you can safely ignore this email.</p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>"""

        try:
            from utils.email_service import EmailService, app as email_app
            forgot_password_sender = os.environ.get('MAIL_DEFAULT_SENDER_FORGOT_PASSWORD')
            success, message = EmailService.send_html_email(
                email_app,
                subject,
                [email],
                text_body,
                html_body,
                sender=forgot_password_sender
            )
            if not success:
                logging.error(f"Password reset email failed for {email}: {message}")
        except Exception as email_error:
            logging.error(f"Password reset email exception for {email}: {email_error}")

        log_audit(
            user_id=str(user['id']),
            action_type='PASSWORD_RESET_REQUEST',
            description="Password reset requested",
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )

        return jsonify({'success': True, 'message': success_message}), 200
    except Exception as e:
        logging.error(f"Forgot password error: {str(e)}")
        import traceback
        logging.error(traceback.format_exc())
        return jsonify({'error': 'Unable to process password reset request'}), 500


@app.route('/reset-password/<path:token>', methods=['GET'])
def reset_password_page(token):
    db_session = SessionLocal()
    try:
        reset_record = db_session.query(PasswordResetToken).filter(
            PasswordResetToken.token_hash == _hash_reset_token(token),
            PasswordResetToken.used_at.is_(None)
        ).first()

        is_valid = bool(reset_record and _normalize_utc(reset_record.expires_at) > _utc_now())
        return render_template('reset_password.html', token=token if is_valid else '', is_valid=is_valid)
    except Exception as e:
        logging.error(f"Reset password page error: {str(e)}")
        return render_template('reset_password.html', token='', is_valid=False)
    finally:
        db_session.close()


@app.route('/reset-password/<path:token>', methods=['POST'])
# @limiter.limit("5 per minute", methods=['POST'])
def reset_password(token):
    db_session = SessionLocal()
    try:
        data = request.get_json() if request.is_json else request.form
        new_password = (data or {}).get('password') or (data or {}).get('new_password')
        confirm_password = (data or {}).get('confirm_password')

        if not new_password:
            return jsonify({'error': 'New password is required'}), 400

        if confirm_password and new_password != confirm_password:
            return jsonify({'error': 'Passwords do not match'}), 400

        is_valid_password, error_msg = validate_password(new_password)
        if not is_valid_password:
            return jsonify({'error': error_msg}), 400

        reset_record = db_session.query(PasswordResetToken).filter(
            PasswordResetToken.token_hash == _hash_reset_token(token),
            PasswordResetToken.used_at.is_(None)
        ).first()

        if not reset_record or _normalize_utc(reset_record.expires_at) <= _utc_now():
            if reset_record:
                reset_record.used_at = _utc_now()
                db_session.commit()
            return jsonify({'error': 'This reset link is invalid or has expired'}), 400

        user = db_session.query(User).filter(User.id == reset_record.user_id).first()
        if not user or user.status != 'active':
            return jsonify({'error': 'This reset link is invalid or has expired'}), 400

        if check_password_hash(user.password, new_password):
            return jsonify({'error': 'New password must be different from your old password'}), 400

        user.password = generate_password_hash(new_password)
        user.updated_at = func.now()
        reset_record.used_at = _utc_now()
        db_session.commit()

        revoked_count = revoke_all_user_tokens(str(user.id))
        log_audit(
            user_id=str(user.id),
            action_type='PASSWORD_RESET',
            description="User updated their password via reset link",
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent'),
            metadata={'revoked_sessions': revoked_count}
        )

        # Issue authentication tokens to log user in automatically
        role = get_role_by_id(user.role_id) if user.role_id else None
        role_slug = role.get('slug') if role else None

        token_user_data = {
            'id': str(user.id),
            'email': user.email,
            'role': role_slug,
            'first_name': user.first_name,
            'last_name': user.last_name
        }

        access_token, refresh_token, token_info = create_tokens(
            user_id=str(user.id),
            user_data=token_user_data,
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )

        expires = datetime.datetime.utcnow() + datetime.timedelta(minutes=43800)
        refresh_expires = datetime.datetime.utcnow() + datetime.timedelta(days=7)

        redirect_url = url_for('admin.admin_dashboard') if role_slug and role_slug.lower() in ['admin', 'administrator', 'super_admin'] else url_for('dashboard')

        response = jsonify({
            'success': True,
            'message': 'Password updated successfully!',
            'redirect': redirect_url
        })

        is_secure = request.is_secure and not (request.host.startswith('localhost') or request.host.startswith('127.0.0.1'))

        response.set_cookie(
            key='access_token',
            value=access_token,
            httponly=True,
            secure=is_secure,
            samesite='Lax',
            expires=expires
        )

        response.set_cookie(
            key='refresh_token',
            value=refresh_token,
            httponly=True,
            secure=is_secure,
            samesite='Lax',
            expires=refresh_expires
        )

        return response, 200
    except Exception as e:
        db_session.rollback()
        logging.error(f"Reset password error: {str(e)}")
        import traceback
        logging.error(traceback.format_exc())
        return jsonify({'error': 'Failed to reset password'}), 500
    finally:
        db_session.close()


@app.route('/api/reports/review', methods=['GET', 'POST'])
def report_review_route():
    """
    GET: Check if a review/rating has already been submitted for a document/demo session.
    POST: Capture 1-5 star rating and review feedback for a validation report,
    persist in PostgreSQL, and sync directly to Zoho CRM.
    """
    try:
        if request.method == 'GET':
            document_id = request.args.get('document_id')
            demo_session_id = request.args.get('demo_session_id')
            user_id = request.args.get('user_id') or get_current_user_id()

            from modules.reports.review_service import get_report_review
            success, review_data, status_code = get_report_review(
                document_id=document_id,
                demo_session_id=demo_session_id,
                user_id=user_id
            )
            if not success:
                return jsonify({'success': False, 'has_reviewed': False}), status_code

            return jsonify({
                'success': True,
                'has_reviewed': bool(review_data),
                'review': review_data
            }), 200

        data = request.get_json(silent=True) or {}
        
        current_user_id = get_current_user_id()
        user_id = data.get('user_id') or current_user_id
        
        rating = data.get('rating')
        if rating is not None:
            try:
                rating = int(rating)
            except (ValueError, TypeError):
                return jsonify({'error': 'Rating must be an integer between 1 and 5'}), 400

        review_text = data.get('review_text') or data.get('review') or data.get('feedback')
        document_id = data.get('document_id')
        demo_session_id = data.get('demo_session_id')
        processing_run_id = data.get('processing_run_id')

        from modules.reports.review_service import submit_report_review
        success, result, status_code = submit_report_review(
            rating=rating,
            review_text=review_text,
            user_id=user_id,
            document_id=document_id,
            demo_session_id=demo_session_id,
            processing_run_id=processing_run_id
        )

        if not success:
            return jsonify({'error': result}), status_code

        return jsonify({'success': True, 'message': 'Review submitted successfully', 'review': result}), status_code
    except Exception as e:
        logging.error(f"Error handling report review: {e}")
        return jsonify({'error': 'Internal server error'}), 500



@app.route('/reset-password-success', methods=['GET'])
def reset_password_success():
    return render_template('reset_password_success.html')

    
@app.route('/register', methods=['GET', 'POST'])
# @limiter.limit("5 per minute; 10 per hour", methods=['POST'])
def register():
    """
    User registration API endpoint
    
    Expected JSON payload:
    {
        "email": "user@example.com",
        "password": "SecurePass123",
        "first_name": "John",
        "last_name": "Doe",
        "phone":"9134567899"
        "status": "active"  # optional
        "role": "user"      # optional
        "organization_id": "uuid"  # optional - if not provided, assigns to "Non-Organization"
    }
    
    Returns:
        JSON response with success status and user data or error message
    """
    if request.method == 'GET':
        roles = get_all_roles()
        
        # Pre-fill email from query parameters or demo session
        email = normalize_email(request.args.get('email', ''))
        demo_session_id = request.args.get('demo_session')
        agreed_from_demo = request.args.get('agreed', 'false').lower() == 'true'
        
        if demo_session_id:
            from demo.demo_service import get_demo_session
            demo_session = get_demo_session(demo_session_id)
            if demo_session:
                if not email:
                    email = normalize_email(demo_session.get('email', ''))
                if demo_session.get('accept_terms'):
                    agreed_from_demo = True
        
        return render_template('register.html', roles=roles, email=email, agreed_from_demo=agreed_from_demo)
    
    try:
        # Get JSON data
        if not request.is_json:
            return jsonify({'error': 'Content-Type must be application/json'}), 400
        
        data = request.get_json()
        
        email = normalize_email(data.get('email', ''))
        password = data.get('password', '')
        first_name = data.get('first_name', '').strip()
        last_name = data.get('last_name', '').strip()
        phone = data.get('phone', '')
        status = data.get('status', 'active')
        # Registrations are user-only for now; do not trust client-submitted role values.
        role_name = 'user'
        organization_name = data.get('organization_name', None)
        is_demo = data.get('is_demo', False) # Origin flag
        accept_terms = data.get('accept_terms', False)

        if not email:
            return jsonify({'error': 'Email is required'}), 400
        
        if not validate_email(email):
            return jsonify({'error': 'Invalid email format'}), 400
        
        if not password:
            return jsonify({'error': 'Password is required'}), 400
        
        is_valid, error_msg = validate_password(password)
        if not is_valid:
            return jsonify({'error': error_msg}), 400

        if get_user_by_email(email):
            return jsonify({'error': 'User already exists'}), 409
        
        # if not phone:
        #   return jsonify({'error': 'Phone number is required'}), 400

        role = get_role_by_slug(role_name)
        if not role:
            return jsonify({'error': f'Invalid role: {role_name}'}), 400
        

        # Get organization - if not selected, use default "Non-Organization"
        if organization_name:
            org = get_or_create_organization(organization_name)
            organization_id = org['id'] if org else None
        else:
            default_org = ensure_default_organization()
            organization_id = default_org['id'] if default_org else None
      
        if role['slug'] == 'super_admin':
            organization_id = None

        success, user, error_message = create_user(
            email=email,
            password=password,
            first_name=first_name or None,
            last_name=last_name or None,
            # phone=phone,
            status=status,
            role_id=role['id'],
            organization_id=organization_id,
            is_demo=is_demo,
            accept_terms=accept_terms,
            origin_source=session.get('origin_source', 'direct'),
            **get_session_utm_fields()
        )
        
        if success and user:
            # If user registered from a demo or has previous demo sessions, 
            # mark those demo sessions as registered and sync to Zoho CRM.
            try:
                session_db = SessionLocal()
                from database.models import DemoSession
                matching_demo_sessions = session_db.query(DemoSession).filter(
                    func.lower(DemoSession.email) == email.lower()
                ).all()
                demo_session_ids = [str(ds.id) for ds in matching_demo_sessions]

                session_db.query(DemoSession).filter(
                    func.lower(DemoSession.email) == email.lower()
                ).update({"is_registered": True, "status": "converted"}, synchronize_session=False)
                session_db.commit()
                session_db.close()

                for ds_id in demo_session_ids:
                    try:
                        zoho_service.sync_demo_session_in_background(ds_id)
                    except Exception as ze:
                        logging.error(f"Failed to trigger Zoho demo-conversion sync for session {ds_id}: {ze}")
            except Exception as ds_err:
                logging.error(f"Failed to update DemoSession registration status: {ds_err}")
        
        if not success:
            status_code = 409 if error_message and 'already exists' in error_message.lower() else 400
            return jsonify({'error': error_message}), status_code

        token_user_data = {
            'id': str(user.get('id')),
            'email': user.get('email'),
            'role': role['slug'],
            'first_name': user.get('first_name'),
            'last_name': user.get('last_name'),
            'phone': user.get('phone')
            
        }

        access_token, refresh_token, token_info = create_tokens(
            user_id=str(user.get('id')),
            user_data=token_user_data,
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )

        # Log audit for registration
        log_audit(
            user_id=str(user.get('id')),
            action_type='USER_CREATE',
            description=f"New user registered: {email}",
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent'),
            metadata={'email': email, 'role': role['slug']}
        )

        # Sync to Zoho CRM after registration (Async)
        try:
            zoho_service.sync_in_background(str(user.get('id')))
        except Exception as ze:
            logging.error(f"Failed to trigger Zoho registration sync: {ze}")

        # Log source tracking for the registered user
        source = session.get('origin_source', 'direct')
        log_audit(
            user_id=str(user.get('id')),
            action_type='USER_TRACKING',
            description=f"User origin identified: {source}",
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent'),
            metadata={'origin_source': source}
        )

        expires = datetime.datetime.utcnow() + datetime.timedelta(minutes=43800)  # Access token expiry
        refresh_expires = datetime.datetime.utcnow() + datetime.timedelta(days=7)  # Refresh token expiry

        redirect_url = url_for('admin.admin_dashboard') if role['slug'] and role['slug'].lower() in ['admin', 'administrator', 'super_admin'] else url_for('dashboard')

        response = jsonify({
            'success': True,
            'message': 'User registered successfully',
            'redirect': redirect_url,
            'user': {
                'id': user.get('id'),
                'email': user.get('email'),
                'first_name': user.get('first_name'),
                'last_name': user.get('last_name'),
                'phone': user.get('phone'),
                'status': user.get('status'),
                'role': role['slug'],
                'created_at': user.get('created_at').isoformat()
            }
        })

        response.set_cookie(
            key='access_token',
            value=access_token,
            httponly=True,
            secure=request.is_secure,
            samesite='Lax',
            expires=expires
        )

        response.set_cookie(
            key='refresh_token',
            value=refresh_token,
            httponly=True,
            secure=request.is_secure,
            samesite='Lax',
            expires=refresh_expires
        )

        return response, 201
            
    except Exception as e:
        error_message = str(e)
        logging.error(f"Registration error: {error_message}")
        import traceback
        logging.error(traceback.format_exc())
        return jsonify({'error': f'An error occurred during registration: {error_message}'}), 500


@app.route('/demo-upgrade-bypass/<demo_session_id>')
def demo_upgrade_bypass(demo_session_id):
    """
    Bypass manual registration for demo users.
    Automatically creates a user account with a default password and redirects to profile.
    """
    try:
        from demo.demo_service import get_demo_session
        demo_session = get_demo_session(demo_session_id)
        
        if not demo_session:
            flash("Demo session not found.", "error")
            return redirect(url_for('demo.demo_page'))

        email = demo_session.get('email')
        if not email:
            flash("No email associated with this demo session. Please register manually.", "error")
            return redirect(url_for('register', demo_session=demo_session_id, upgrade='true'))

        # Check if user already exists
        user = get_user_by_email(email)
        default_password = generate_random_password()
        
        credentials_emailed = False
        if not user:
            # Create a new user with default password
            role = get_role_by_slug('user')
            if not role:
                flash("Default user role not found.", "error")
                return redirect(url_for('register', demo_session=demo_session_id, upgrade='true'))

            # Get default organization
            default_org = ensure_default_organization()
            organization_id = default_org['id'] if default_org else None

            # Extract first name from email
            first_name = email.split('@')[0].capitalize()

            success, user, error_message = create_user(
                email=email,
                password=default_password,
                first_name=first_name,
                last_name="Demo",
                status='active',
                role_id=role['id'],
                organization_id=organization_id,
                is_demo=True,
                accept_terms=demo_session.get('accept_terms', False),
                origin_source=demo_session.get('origin_source', 'direct'),
                utm_source=demo_session.get('utm_source'),
                utm_medium=demo_session.get('utm_medium'),
                utm_campaign=demo_session.get('utm_campaign'),
                utm_content=demo_session.get('utm_content'),
                utm_term=demo_session.get('utm_term')
            )

            if not success:
                logging.error(f"Auto-registration failed: {error_message}")
                flash(f"Auto-registration failed: {error_message}", "error")
                return redirect(url_for('register', demo_session=demo_session_id, upgrade='true', email=email))

            flash(
                f"Account created! Your login details have been sent to <strong>{email}</strong>. "
                f"Please check your inbox (and spam folder).",
                "success"
            )

            try:
                from utils.email_service import EmailService, app as email_app

                login_url = url_for('login', _external=True)
                set_password_url = generate_password_reset_url_for_user(user.get('id'))
                html_body = render_template(
                    'emails/welcome_email.html',
                    first_name=first_name,
                    email=email,
                    default_password=default_password,
                    login_url=login_url,
                    set_password_url=set_password_url,
                )
                emailed, email_result = EmailService.send_demo_credentials_email(
                    email_app,
                    email,
                    default_password,
                    first_name,
                    login_url,
                    html_body,
                )
                credentials_emailed = bool(emailed)
                if credentials_emailed:
                    logging.info(f"Welcome credentials email sent to {email}")
                else:
                    logging.error(f"Failed to send welcome email to {email}: {email_result}")
                    flash(
                        f"Account created, but we could not send the email. "
                        f"Your temporary password is: <strong>{default_password}</strong>.",
                        "warning"
                    )
            except Exception as email_err:
                logging.error(f"Failed to send welcome email to {email}: {email_err}")
                flash(
                    f"Account created, but we could not send the email. "
                    f"Your temporary password is: <strong>{default_password}</strong>.",
                    "warning"
                )
        else:
            flash("You are already registered. Logging you in now.", "info")

        # Log the user in
        role = get_role_by_id(user.get('role_id'))
        role_slug = role.get('slug') if role else 'user'

        token_user_data = {
            'id': str(user['id']),
            'email': user['email'],
            'role': role_slug,
            'first_name': user.get('first_name'),
            'last_name': user.get('last_name')
        }

        access_token, refresh_token, token_info = create_tokens(
            user_id=str(user['id']),
            user_data=token_user_data,
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )

        # Mark demo sessions as converted
        try:
            session_db = SessionLocal()
            from database.models import DemoSession
            session_db.query(DemoSession).filter(
                func.lower(DemoSession.email) == email.lower()
            ).update({"is_registered": True, "status": "converted"}, synchronize_session=False)
            session_db.commit()
            session_db.close()
            
            # Sync to Zoho
            zoho_service.sync_in_background(str(user['id']))
        except Exception as e:
            logging.error(f"Error updating demo session status in bypass: {e}")

        # Set cookies and redirect
        expires = datetime.datetime.utcnow() + datetime.timedelta(minutes=43800)
        refresh_expires = datetime.datetime.utcnow() + datetime.timedelta(days=7)

        profile_kwargs = {
            'demo_session': demo_session_id,
            'upgrade': 'true',
        }
        if credentials_emailed:
            profile_kwargs['credentials_emailed'] = '1'

        response = make_response(redirect(url_for('profile_page', **profile_kwargs)))
        
        response.set_cookie(
            key='access_token',
            value=access_token,
            httponly=True,
            secure=request.is_secure,
            samesite='Lax',
            expires=expires
        )

        response.set_cookie(
            key='refresh_token',
            value=refresh_token,
            httponly=True,
            secure=request.is_secure,
            samesite='Lax',
            expires=refresh_expires
        )

        return response

    except Exception as e:
        logging.error(f"Bypass error: {str(e)}")
        import traceback
        logging.error(traceback.format_exc())
        flash("An error occurred during automatic registration.", "error")
        return redirect(url_for('register', demo_session=demo_session_id, upgrade='true'))


@app.route('/api/roles', methods=['GET'])
def get_roles():
    """
    Get all roles from database
    """
    try:
        roles = get_all_roles()
        for role in roles:
            if role.get('id'):
                role['id'] = str(role['id'])
        return jsonify({'success': True, 'roles': roles}), 200
    except Exception as e:
        logging.error(f"Error getting roles: {str(e)}")
        return jsonify({'error': 'An error occurred fetching roles'}), 500


@app.route('/refresh-token', methods=['POST'])
# @limiter.limit("10 per minute", methods=['POST'])
def refresh_token():
    """
    Refresh access token using refresh token
    """
    try:
        refresh_token = request.cookies.get('refresh_token')
        
        if not refresh_token:
            return jsonify({'error': 'Refresh token not found'}), 401
        
        is_valid, token_record, error = validate_refresh_token(refresh_token)
        
        if not is_valid:
            return jsonify({'error': error or 'Invalid refresh token'}), 401
        
        user = get_user_by_id(token_record['user_id'])
        if not user:
            return jsonify({'error': 'User not found'}), 404
        
        role = get_role_by_id(user.get('role_id'))
        role_slug = role.get('slug') if role else None
        
        token_user_data = {
            'id': str(user['id']),
            'email': user['email'],
            'role': role_slug,
            'first_name': user.get('first_name'),
            'last_name': user.get('last_name')
        }
        
        success, new_access_token, error_msg, old_access_token = refresh_access_token(
            refresh_token,
            token_user_data
        )
        
        if not success:
            return jsonify({'error': error_msg or 'Failed to refresh token'}), 401
        
        expires = datetime.datetime.utcnow() + datetime.timedelta(minutes=43800)
        
        response = jsonify({
            'success': True,
            'message': 'Token refreshed successfully'
        })
        
        response.set_cookie(
            key='access_token',
            value=new_access_token,
            httponly=True,
            secure=request.is_secure,
            samesite='Lax',
            expires=expires
        )
        
        return response, 200
        
    except Exception as e:
        logging.error(f"Token refresh error: {str(e)}")
        import traceback
        logging.error(traceback.format_exc())
        return jsonify({'error': 'An error occurred during token refresh'}), 500


@app.route('/update-password', methods=['POST'])
@login_required
# @limiter.limit("5 per minute", methods=['POST'])
def update_password(user_email):
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'Invalid JSON payload'}), 400

        current_password = data.get('current_password')
        new_password = data.get('new_password')

        if not current_password or not new_password:
            return jsonify({'error': 'Current and new password are required'}), 400

        user = get_user_by_email(user_email)
        if not user:
            return jsonify({'error': 'User not found'}), 404

        
        is_valid, _ = verify_password(user['email'], current_password)
        if not is_valid:
         return jsonify({'error': 'Current password is incorrect'}), 401


        is_valid, error_msg = validate_password(new_password)
        if not is_valid:
            return jsonify({'error': error_msg}), 400

        hashed_password = generate_password_hash(new_password)
 
        update_user_password(user['id'], hashed_password)
 
        log_audit(
            user_id=str(user['id']),
            action_type='PASSWORD_CHANGE',
            description="User changed their password",
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )

       # revoke_all_user_tokens(user['id'])
        
        response = jsonify({
            "success": True,
            "message": "Password updated successfully. Please login again."
        })
        # response.set_cookie(
        #     "access_token",
        #     "",
        #     expires=0,
        #     httponly=True,
        #     samesite="Lax"
        # )
        # response.set_cookie(
        #     "refresh_token",
        #     "",
        #     expires=0,
        #     httponly=True,
        #     samesite="Lax"
        # )

        return response, 200

    except Exception as e:
        logging.error(f"Update password error: {str(e)}")
        return jsonify({'error': 'Failed to update password'}), 500
    

@app.route("/profile", methods=["GET"])
@login_required
def get_profile(user_email):
    user = get_user_by_email(user_email)
    if not user:
        return jsonify({"success": False, "message": "User not found"}), 404

    role = get_role_by_id(user.get("role_id"))

    first_name = user.get("first_name")
    last_name = user.get("last_name") or ""
    fn_lower = (first_name or "").strip().lower()
    ln_lower = (last_name or "").strip().lower()

    if fn_lower in ["wordpress", "wordpress user"] or f"{fn_lower} {ln_lower}".strip() in ["wordpress user", "wordpress"]:
        first_name = user["email"]
        last_name = ""

    return jsonify({
        "success": True,
        "data": {
            "id": user["id"],
            "email": user["email"],
            "first_name": first_name,
            "last_name": last_name,
            "role": role.get("slug"),
            "phone": user.get("phone"), 
            "status": user["status"],
            "created_at": user["created_at"]
        }
    }), 200
    
    
@app.route("/update_profile", methods=["PUT", "POST"])
@login_required
def update_profile(user_email):
    session = SessionLocal()
    try:
        user = session.query(User).filter(func.lower(User.email) == user_email.lower()).first()
        if not user:
            return jsonify({"success": False, "message": "User not found"}), 404

        data = request.get_json()
        first_name = data.get("first_name")
        last_name = data.get("last_name")
        phone = data.get("phone") 

        if first_name is not None:
            user.first_name = first_name
        if last_name is not None:
            user.last_name = last_name
        if phone is not None:
            user.phone = phone

        session.commit()

        log_audit(
            user_id=str(user.id),
            action_type='USER_UPDATE',
            description="User updated their profile",
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent'),
            metadata={'first_name': first_name, 'last_name': last_name}
        )

        return jsonify({
            "success": True,
            "message": "Profile updated successfully"
        }), 200
    except Exception as e:
        session.rollback()
        logging.error(f"Error updating profile: {e}")
        return jsonify({"success": False, "message": "Failed to update profile"}), 500
    finally:
        session.close()
    
    
@app.route('/dashboard')
@login_required
def dashboard(user_email):
    user = get_user_by_email(user_email)

    if not user:
        flash("User not found", "error")
        return redirect(url_for("login"))

    first_name = (user.get('first_name') or '').strip()
    last_name = (user.get('last_name') or '').strip()

    name_parts = [p for p in [first_name, last_name] if p and p.lower() != 'none']
    full_name = ' '.join(name_parts).strip()
    if not full_name:
        full_name = user_email

    # Fetch wallet and calculate credits
    user_id = user.get('id')
    available_credits = 0
    total_credits = 0
    credit_percent = 0
    
    if user_id:
        wallet = get_wallet(user_id)
        if wallet:
            available_credits = wallet.get('available_credits', 0)
            total_credits = wallet.get('total_credits', 0)
            if total_credits > 0:
                credit_percent = int((available_credits / total_credits) * 100)
    
    # Calculate initials
    initials = ""
    if first_name and first_name.lower() != 'none': initials += first_name[0].upper()
    if last_name and last_name.lower() != 'none': initials += last_name[0].upper()
    if not initials and user_email:
        initials = user_email[0].upper()

    from demo.demo_service import get_demo_usage_count_by_email
    free_validation_used = (
        request.args.get('free_validation_used') == '1'
        or get_demo_usage_count_by_email(user_email) > 0
    )
    show_credits_required_banner = free_validation_used and available_credits == 0

    response = make_response(
        render_template(
            'index.html',
            user=full_name or user_email,
            email=user_email,
            available_credits=available_credits,
            credit_percent=credit_percent,
            user_initials=initials,
            delay_seconds=APP_PROCESSING_DELAY_SECONDS,
            show_credits_required_banner=show_credits_required_banner
        )
    )

    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


@app.route('/logout', methods=['POST'])
def logout():
    try:
        access_token = request.cookies.get('access_token')
        refresh_token = request.cookies.get('refresh_token')

        if access_token:
            revoke_token_by_access_token(access_token)
        if refresh_token:
            revoke_token_by_refresh_token(refresh_token)

        user_id = None
        if access_token:
            is_valid, payload, error = validate_access_token(access_token)
            if is_valid:
                user_id = payload.get('id')

        log_audit(
            user_id=str(user_id) if user_id else None,
            action_type='LOGOUT',
            description="User logged out",
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )

        response = make_response(redirect(url_for('login')))
        response.set_cookie(
            'access_token',
            '',
            expires=0,
            httponly=True,
            secure=request.is_secure,
            samesite='Lax'
        )
        response.set_cookie(
            'refresh_token',
            '',
            expires=0,
            httponly=True,
            secure=request.is_secure,
            samesite='Lax'
        )

        return response

    except Exception as e:
        print("Logout error:", e)
        response = make_response(redirect(url_for('login')))
        response.set_cookie('access_token', '', expires=0)
        response.set_cookie('refresh_token', '', expires=0)
        return response


@app.errorhandler(404)
def not_found(error):
    return render_template('page-404.html'), 404



@app.route("/json-data")
@login_required
def json_data(email):
	with open("./combined.json", encoding="utf-8") as f:
		data = json.load(f)
 
	merged = {}
	for obj in data:
		merged.update(obj)

	return jsonify(merged)


@app.route("/validator-info")
def validator_info():
    doc_id = request.args.get('document_id')
    demo_session_id = request.args.get('demo_session_id')
    
    session_db = SessionLocal()
    try:
        data = {}
        if doc_id:
            doc = session_db.query(Document).filter(Document.id == uuid.UUID(doc_id)).first()
            if doc:
                data = {
                    "uoc_extraction": doc.uoc_extraction or {},
                    "validator_info": doc.validator_info or [],
                    "document_name": doc.document_name or "",
                    "documents_validated": validated_document_names(doc)
                }
        elif demo_session_id:
            demo = session_db.query(DemoSession).filter(DemoSession.id == uuid.UUID(demo_session_id)).first()
            if demo:
                data = {
                    "uoc_extraction": demo.uoc_extraction or {},
                    "validator_info": demo.validator_info or [],
                    "document_name": getattr(demo, "document_name", "") or getattr(demo, "session_name", "") or ""
                }
        # No fallback to validator.json — return empty structure if no ID given
        return jsonify(data)
    except Exception as e:
        logging.error(f"Error fetching validator info: {e}")
        return jsonify({"error": str(e)}), 500
    finally:
        session_db.close()

@app.route("/save-validator", methods=["POST"])
def save_validator():
    try:
        data = request.get_json()
        doc_id = data.get("document_id")
        demo_session_id = data.get("demo_session_id")
        identifier = data.get("id")

        session_db = SessionLocal()
        try:
            record = None
            if doc_id:
                record = session_db.query(Document).filter(Document.id == uuid.UUID(doc_id)).first()
            elif demo_session_id:
                record = session_db.query(DemoSession).filter(DemoSession.id == uuid.UUID(demo_session_id)).first()

            if record is None:
                return jsonify(success=False, error="No matching document or demo session found"), 404

            existing_list = list(record.validator_info or [])

            if identifier:
                updated = False
                for idx, item in enumerate(existing_list):
                    if item.get("id") == identifier:
                        existing_list[idx] = data
                        updated = True
                        break
                if not updated:
                    existing_list.append(data)
            else:
                existing_list.append(data)

            record.validator_info = existing_list
            session_db.commit()
        except Exception as db_err:
            session_db.rollback()
            raise db_err
        finally:
            session_db.close()

        return jsonify(success=True, data=data)
    except Exception as e:
        return jsonify(success=False, error=str(e)), 500

@app.route("/version")
def get_version():
    version_file = os.path.join(app.root_path, ".build-version")
    with open(version_file, "r") as f:
        first_line = f.readline().strip()  
    return Response(first_line, mimetype="text/plain")


def set_value(data, path, value):
    keys = path.split(".")
    ref = data
    for k in keys[:-1]:
        if isinstance(ref, list):
            k = int(k) if k.isdigit() else k
            ref = ref[k]
        else:
            ref = ref[k]
    last_key = keys[-1]
    if isinstance(ref, list) and last_key.isdigit():
        last_key = int(last_key)
    ref[last_key] = value

@app.route("/update-json", methods=["POST"])
@login_required
def update_json(email):
    # Check user role - only admin/administrator can edit
    user = get_user_by_email(email)
    if not user:
        return jsonify(success=False, error="User not found"), 404
    
    role_obj = get_role_by_id(user.get('role_id'))
    user_role = role_obj.get('slug') if role_obj else 'user'
    
    if user_role.lower() not in ['admin', 'administrator', 'super_admin']:
        return jsonify(success=False, error="You do not have permission to edit this report"), 403
    
    req = request.get_json()
    path = req.get("path")
    value = req.get("value")
    doc_id = req.get("doc_id")

    with open(JSON_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    root_key = path.split(".")[0]
    obj = next((item for item in data if root_key in item), None)

    if not obj:
        return jsonify(success=False, error=f"Root key '{root_key}' not found"), 400

    sub_path = ".".join(path.split(".")[1:])
    set_value(obj[root_key], sub_path, value)

    with open(JSON_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)

    return jsonify(success=True, path=path, value=value)


@app.route('/assessment')
@login_required
def assessment(email): 
    doc_id = request.args.get('doc_id')
    access_token = request.cookies.get('access_token')
    if access_token:
        is_valid, payload, error = validate_access_token(access_token)
        if is_valid:
            email = payload.get('sub')

    user = get_user_by_email(email)
    if not user:
        flash('User not found.', 'error')
        return redirect(url_for('login'))

    user_id = str(user['id'])
    fn = (user.get('first_name') or '').strip()
    ln = (user.get('last_name') or '').strip()
    full_name = ' '.join([p for p in [fn, ln] if p and p.lower() != 'none']).strip() or email
    role_obj = get_role_by_id(user.get('role_id'))
    user_role = role_obj.get('slug') if role_obj else 'user'
    is_admin = user_role.lower() in ['admin', 'administrator', 'super_admin']

    session = SessionLocal()
    try:
        doc_query = session.query(Document).filter(Document.id == uuid.UUID(doc_id))
        if not is_admin:
            doc_query = doc_query.filter(Document.uploaded_by == uuid.UUID(user_id))
            
        doc = doc_query.first()

        if not doc:
            flash('Document not found or access denied.', 'error')
            return redirect(url_for('dashboard'))

        branding_profile = None
        if doc.branding_profile_id:
            branding_profile = get_branding_profile(str(doc.branding_profile_id))
            if branding_profile and isinstance(branding_profile.get('theme'), str):
                try:
                    branding_profile['theme'] = json.loads(branding_profile['theme'])
                except:
                    branding_profile['theme'] = {}

        pr = session.query(ProcessingRun).filter(
            ProcessingRun.document_id == uuid.UUID(doc_id)
        ).order_by(desc(ProcessingRun.executed_at)).first()

        if not pr:
            flash('No processing run found for this document.', 'error')
            return redirect(url_for('dashboard'))

        results = get_combined_agent_outputs(str(pr.id))

        return render_template('assessment.html',
                             results=results,
                             user=full_name,
                             branding=branding_profile,
                             document_id=doc_id,
                             processing_run_id=str(pr.id),
                             role=user_role)

    except Exception as e:
        logger.error(f"Error loading assessment: {str(e)}")
        flash(f'Error loading assessment: {str(e)}', 'error')
        return redirect(url_for('dashboard'))
    finally:
        session.close()


@app.route('/rectification-plan/<processing_run_id>')
@login_required
def rectification_plan(email, processing_run_id):
    """View the Rectification Plan for a given processing run.

    Credit logic:
      - If a plan has already been generated for this processing_run_id → serve it for free (idempotent).
      - If no plan exists → deduct 1 credit, generate synchronously, persist, then render.
    """
    from utils.persistence import get_rectification_plan, deduct_one_credit_simple, persist_agent_output
    from Agent.rectification_plan_agent import rectification_plan_agent
    from modules.credit_system.service import get_wallet

    access_token = request.cookies.get('access_token')
    if access_token:
        is_valid, payload, error = validate_access_token(access_token)
        if is_valid:
            email = payload.get('sub')

    user = get_user_by_email(email)
    if not user:
        flash('User not found.', 'error')
        return redirect(url_for('login'))

    user_id = str(user['id'])

    db_session = SessionLocal()
    try:
        # Resolve the processing run to get document ownership info
        pr = db_session.query(ProcessingRun).filter(
            ProcessingRun.id == uuid.UUID(processing_run_id)
        ).first()

        if not pr:
            flash('Processing run not found.', 'error')
            return redirect(url_for('dashboard'))

        # Verify ownership (admins can see all, users only their own)
        role_obj = get_role_by_id(user.get('role_id'))
        user_role = role_obj.get('slug') if role_obj else 'user'
        is_admin = user_role.lower() in ['admin', 'administrator', 'super_admin']

        doc = db_session.query(Document).filter(Document.id == pr.document_id).first()
        if not doc:
            flash('Document not found.', 'error')
            return redirect(url_for('dashboard'))

        if not is_admin and str(doc.uploaded_by) != user_id:
            flash('Access denied.', 'error')
            return redirect(url_for('dashboard'))

        # Keep rectification exports consistent with the validation report.
        branding_profile = None
        if doc.branding_profile_id:
            branding_profile = get_branding_profile(str(doc.branding_profile_id))
            if branding_profile and isinstance(branding_profile.get('theme'), str):
                try:
                    branding_profile['theme'] = json.loads(branding_profile['theme'])
                except (TypeError, ValueError):
                    branding_profile['theme'] = {}

        # Check if plan already exists (idempotency)
        existing_plan = get_rectification_plan(processing_run_id)

        if existing_plan is None:
            # No existing plan — check credits
            wallet = get_wallet(user_id)
            available = (wallet or {}).get('available_credits', 0)

            if available < 1:
                flash('Insufficient credits to generate a Rectification Plan. Please top up your account.', 'error')
                return redirect(url_for('assessment', doc_id=str(doc.id)))

            # Deduct 1 credit before generation
            deducted = deduct_one_credit_simple(user_id, reason='RECTIFICATION_PLAN')
            if not deducted:
                flash('Credit deduction failed. Please try again.', 'error')
                return redirect(url_for('assessment', doc_id=str(doc.id)))

            # Generate plan synchronously
            agent_state = {'processing_run_id': processing_run_id}
            agent_result = rectification_plan_agent(agent_state)

            if not agent_result or not agent_result.get('rectification_plan_output'):
                flash('Rectification Plan generation failed. Your credit has been returned — please contact support if this persists.', 'error')
                logger.error(f"Rectification plan generation failed for processing_run_id={processing_run_id}")
                return redirect(url_for('assessment', doc_id=str(doc.id)))

            plan_data = agent_result['rectification_plan_output']

            # Persist
            try:
                persist_agent_output('rectification_plan_agent', plan_data, processing_run_id)
            except Exception as persist_err:
                logger.error(f"Failed to persist rectification plan: {persist_err}")
                # Non-fatal — we still have the plan in memory, render it
        else:
            plan_data = existing_plan

        # Build document metadata for template
        unit_info = {}
        uoc_extraction = doc.uoc_extraction or {}
        if isinstance(uoc_extraction, dict):
            unit = uoc_extraction.get('unit', {})
            unit_info = {
                'unit_code': unit.get('unit_code') or doc.uoc_code or '',
                'unit_title': unit.get('unit_title') or doc.unit_title or doc.document_name or '',
            }

        fn = (user.get('first_name') or '').strip()
        ln = (user.get('last_name') or '').strip()
        full_name = ' '.join([p for p in [fn, ln] if p and p.lower() != 'none']).strip() or email

        return render_template(
            'rectification_plan.html',
            plan=plan_data,
            unit_info=unit_info,
            user=full_name,
            document_id=str(doc.id),
            processing_run_id=processing_run_id,
            role=user_role,
            branding=branding_profile,
        )

    except Exception as e:
        logger.error(f"Error loading rectification plan: {str(e)}")
        flash(f'Error loading rectification plan: {str(e)}', 'error')
        return redirect(url_for('dashboard'))
    finally:
        db_session.close()


# ==========================================
# Automated AI Rectification - Word document
# ==========================================

# In-process registry of running generations, mirroring _background_job_errors.
# Keyed by processing_run_id. The DB row is the source of truth for completion;
# this only tracks "in flight" and "failed" so the UI can poll.
_rectified_docx_jobs = {}

# Credits charged per generated document. Defaults to 0 - the rectification plan
# itself is already a paid step. Set the env var to charge for the Word output.
RECTIFIED_DOCX_CREDIT_COST = int(os.environ.get('RECTIFIED_DOCX_CREDIT_COST', 0))


def _authorise_processing_run(email, processing_run_id):
	"""Resolve a processing run the caller is allowed to see.

	Returns (document, error_response). Mirrors the ownership check used by the
	/rectification-plan route: admins see everything, users see their own.
	"""
	user = get_user_by_email(email)
	if not user:
		return None, (jsonify({'success': False, 'error': 'User not found'}), 404)

	db_session = SessionLocal()
	try:
		try:
			run_uuid = uuid.UUID(str(processing_run_id))
		except (ValueError, AttributeError):
			return None, (jsonify({'success': False, 'error': 'Invalid processing run id'}), 400)

		pr = db_session.query(ProcessingRun).filter(ProcessingRun.id == run_uuid).first()
		if not pr:
			return None, (jsonify({'success': False, 'error': 'Processing run not found'}), 404)

		doc = db_session.query(Document).filter(Document.id == pr.document_id).first()
		if not doc:
			return None, (jsonify({'success': False, 'error': 'Document not found'}), 404)

		role_obj = get_role_by_id(user.get('role_id'))
		user_role = (role_obj.get('slug') if role_obj else 'user') or 'user'
		is_admin = user_role.lower() in ['admin', 'administrator', 'super_admin']

		if not is_admin and str(doc.uploaded_by) != str(user['id']):
			return None, (jsonify({'success': False, 'error': 'Access denied'}), 403)

		db_session.expunge(doc)
		return doc, None
	finally:
		db_session.close()


def _generate_rectified_docx_background(flask_app, processing_run_id):
	with flask_app.app_context():
		try:
			result = generate_rectified_document(processing_run_id)
			if result.get('success'):
				_rectified_docx_jobs.pop(str(processing_run_id), None)
				logging.info("Rectified docx ready for processing run %s", processing_run_id)
			else:
				_rectified_docx_jobs[str(processing_run_id)] = {
					'status': 'failed',
					'error': result.get('error') or 'Generation failed',
				}
				logging.error(
					"Rectified docx generation failed for %s: %s",
					processing_run_id, result.get('error'),
				)
		except Exception as e:
			logging.error("Rectified docx generation crashed for %s: %s", processing_run_id, e)
			_rectified_docx_jobs[str(processing_run_id)] = {
				'status': 'failed',
				'error': 'An unexpected error occurred while building the document.',
			}


@app.route('/api/rectification/<processing_run_id>/rectified-docx', methods=['POST'])
@login_required
def start_rectified_docx(email, processing_run_id):
	"""Kick off generation of the rectified assessor guide, or return the cached one."""
	doc, error = _authorise_processing_run(email, processing_run_id)
	if error:
		return error

	from utils.persistence import deduct_one_credit_simple, get_auto_rectification_output

	existing = get_auto_rectification_output(processing_run_id)
	if existing and (existing.get('docx_s3_key') or existing.get('docx_local_path')):
		return jsonify({
			'success': True,
			'status': 'ready',
			'cached': True,
			'filename': existing.get('docx_filename'),
			'applied_count': existing.get('applied_count'),
			'skipped_count': existing.get('skipped_count'),
			'download_url': url_for('download_rectified_docx', processing_run_id=processing_run_id),
		})

	job = _rectified_docx_jobs.get(str(processing_run_id))
	if job and job.get('status') == 'processing':
		return jsonify({'success': True, 'status': 'processing'}), 202

	if RECTIFIED_DOCX_CREDIT_COST > 0:
		user = get_user_by_email(email)
		wallet = get_wallet(str(user['id']))
		if (wallet or {}).get('available_credits', 0) < RECTIFIED_DOCX_CREDIT_COST:
			return jsonify({
				'success': False,
				'error': 'Insufficient credits to generate the rectified document.',
			}), 402
		if not deduct_one_credit_simple(str(user['id']), reason='RECTIFIED_DOCX'):
			return jsonify({'success': False, 'error': 'Credit deduction failed.'}), 402

	_rectified_docx_jobs[str(processing_run_id)] = {'status': 'processing'}
	threading.Thread(
		target=_generate_rectified_docx_background,
		args=(app, str(processing_run_id)),
		daemon=True,
	).start()

	return jsonify({'success': True, 'status': 'processing'}), 202


@app.route('/api/rectification/<processing_run_id>/rectified-docx', methods=['GET'])
@login_required
def rectified_docx_status(email, processing_run_id):
	"""Poll target for the generation started above."""
	doc, error = _authorise_processing_run(email, processing_run_id)
	if error:
		return error

	from utils.persistence import get_auto_rectification_output

	record = get_auto_rectification_output(processing_run_id)
	if record and (record.get('docx_s3_key') or record.get('docx_local_path')):
		report = record.get('generation_report') or {}
		return jsonify({
			'success': True,
			'status': 'ready',
			'mode': record.get('mode'),
			'filename': record.get('docx_filename'),
			'applied_count': record.get('applied_count'),
			'skipped_count': record.get('skipped_count'),
			'unaddressed': report.get('unaddressed') or [],
			'download_url': url_for('download_rectified_docx', processing_run_id=processing_run_id),
		})

	job = _rectified_docx_jobs.get(str(processing_run_id))
	if job and job.get('status') == 'failed':
		return jsonify({'success': False, 'status': 'failed', 'error': job.get('error')}), 200
	if job and job.get('status') == 'processing':
		return jsonify({'success': True, 'status': 'processing'})

	return jsonify({'success': True, 'status': 'not_started'})


@app.route('/api/rectification/<processing_run_id>/rectified-docx/download', methods=['GET'])
@login_required
def download_rectified_docx(email, processing_run_id):
	"""Serve the stored document: presigned S3 URL when available, local file otherwise."""
	doc, error = _authorise_processing_run(email, processing_run_id)
	if error:
		return error

	delivery = resolve_rectified_download(processing_run_id)
	if not delivery:
		return jsonify({
			'success': False,
			'error': 'No rectified document has been generated for this report yet.',
		}), 404

	try:
		log_activity(
			user_id=get_current_user_id(),
			event_type='rectified_docx_download',
			document_id=str(doc.id),
			metadata={'processing_run_id': str(processing_run_id)},
		)
	except Exception as e:
		logging.warning(f"Failed to log rectified docx download: {e}")

	if delivery['kind'] == 'url':
		return redirect(delivery['url'])

	return send_file(
		delivery['path'],
		as_attachment=True,
		download_name=delivery['filename'],
		mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
	)


@app.route('/clear_session')
def session_clear():
    cleared_data = {}

    # Only clear combined.json — validator data is now stored in the DB
    files_to_clear = ["./combined.json"]

    for file_path in files_to_clear:
        if os.path.exists(file_path):
            with open(file_path, "r", encoding="utf-8") as f:
                try:
                    previous_data = json.load(f)
                except json.JSONDecodeError:
                    previous_data = []
        else:
            previous_data = []

        cleared_data[file_path] = previous_data

        with open(file_path, "w", encoding="utf-8") as f:
            json.dump([], f, indent=4)

    return {"status": "cleared", "previous_data": cleared_data}

@app.route("/download-pdf", methods=["POST"])
def download_pdf():
    data = request.get_json()
    html_content = data.get("html", "")
    header_html = data.get("headerHtml", "")
    filename = data.get("filename", "report.pdf")

    async def generate_pdf(html_content, header_html):
        if html_content.strip().lower().startswith("<!doctype") or html_content.strip().lower().startswith("<html"):
             styled_html = html_content
        else:
            styled_html = f"""
            <html>
            <head>
                <style>
                    body {{
                        font-family: Arial, sans-serif;
                        margin: 20px;
                        padding: 0;
                    }}
                    
                    body > div, body > table, body > h1, body > h2, body > h3 {{
                        margin-top: 20px;
                    }}
                    
                    table {{
                        width: 100%;
                        border-collapse: collapse;
                    }}
                    th, td {{
                        border: 1px solid #ccc;
                        padding: 8px;
                        text-align: left;
                    }}
                    th {{
                        background-color: #f5f5f5;
                    }} 
                    td.label {{
                        background-color: #e0e0e0;
                        font-weight: bold;
                    }}
                </style>
            </head>
            <body>
                {html_content}
            </body>
            </html>
            """

        async with async_playwright() as p:
            browser = await p.chromium.launch()
            page = await browser.new_page()
            await page.set_content(styled_html, wait_until='networkidle')

            header_template = f"""
            <style>
                * {{
                    -webkit-print-color-adjust: exact !important;
                    print-color-adjust: exact !important;
                    color-adjust: exact !important;
                }}
            </style>
            <div style="width: 100%; padding: 0; margin: 0 50px; box-sizing: border-box; -webkit-print-color-adjust: exact; print-color-adjust: exact; color-adjust: exact;">
                {header_html}
            </div>
            """ if header_html else "<div></div>"

            pdf_bytes = await page.pdf(
                format="A4",
                landscape=True,
                print_background=True,
                margin={"top": "180px", "right": "20px", "bottom": "40px", "left": "20px"},
                display_header_footer=True,
                header_template=header_template,
                footer_template="<div style='width: 100%; text-align: center; font-size: 10px;'></div>"
            )
            await browser.close()
            return pdf_bytes

    pdf_data = asyncio.run(generate_pdf(html_content, header_html))

    response = make_response(pdf_data)
    response.headers["Content-Type"] = "application/pdf"
    response.headers["Content-Disposition"] = f"attachment; filename={filename}"
    return response



@app.route('/upload_files', methods=['POST'])
def upload_files():
	try:
		# Check credits before processing upload
		user_id = get_current_user_id()
		if user_id:
			wallet = get_wallet(str(user_id))
			if not wallet or wallet.get('available_credits', 0) < 1:
				flash('Insufficient credits to process document.', 'error')
				return jsonify({'success': False, 'error': 'Insufficient credits'}), 402

		tg_files = request.files.getlist('trainer_guide')
		logging.info(f"Received {len(tg_files)} Trainer Guide files for upload.")

		if not tg_files or all(f.filename == '' for f in tg_files):
			flash('Trainer Guide file is required.', 'error')
			return redirect(url_for('index'))

		if len(tg_files) > 5:
			flash('Maximum 5 Trainer Guide files allowed.', 'error')
			return redirect(url_for('index'))

		tg_paths = []
		for tg_file in tg_files:
			if tg_file and tg_file.filename != '':
				if not allowed_file(tg_file.filename):
					flash(f'File {tg_file.filename} is not a PDF or DOCX.', 'error')
					return redirect(url_for('index'))

				tg_filename = f"{secure_filename(tg_file.filename)}"
				tg_path = os.path.join(app.config['UPLOAD_FOLDER'], tg_filename)
				tg_file.save(tg_path)
				tg_paths.append(tg_path)

		uploaded = {'trainer_guide': tg_paths}

		# UoC File or Code
		uoc_file = request.files.get('uoc')
		uoc_code = request.form.get('uoc_code', '').strip()
		force_new = request.form.get('force_new', 'false').lower() == 'true'

		# Check for existing UOC assessment (Consolidated Check)
		check_uoc_code = uoc_code
		uoc_path_temp = None

		if not check_uoc_code and uoc_file and uoc_file.filename != '':
			# Need to extract code from file to check existence
			uoc_filename = f"temp_check_{uuid.uuid4().hex}_{secure_filename(uoc_file.filename)}"
			uoc_path_temp = os.path.join(app.config['UPLOAD_FOLDER'], uoc_filename)
			uoc_file.save(uoc_path_temp)
			try:
				state = {"uoc_file_path": uoc_path_temp, "uoc_code": None}
				result_state = extract_uoc(state)
				check_uoc_code = result_state.get('uoc_code')
			except Exception as e:
				logging.error(f"Error extracting UOC code for check: {e}")
		
		if check_uoc_code and not force_new:
			session_db = SessionLocal()
			existing_doc = session_db.query(Document).filter(
				Document.uploaded_by == user_id,
				func.upper(Document.uoc_code) == check_uoc_code.upper()
			).first()
			session_db.close()

			if existing_doc:
				# Cleanup saved files before returning
				for p in tg_paths:
					if os.path.exists(p): os.remove(p)
				if uoc_path_temp and os.path.exists(uoc_path_temp): os.remove(uoc_path_temp)
				
				return jsonify({
					'success': False, 
					'exists': True, 
					'uoc_code': check_uoc_code,
					'existing_doc_id': str(existing_doc.id)
				})

		# If we have a temp UOC file from check, use it; otherwise save if provided
		if uoc_path_temp:
			uploaded['uoc'] = uoc_path_temp
		elif uoc_file and uoc_file.filename != '':
			if allowed_file(uoc_file.filename):
				uoc_filename = f"{secure_filename(uoc_file.filename)}"
				uoc_path = os.path.join(app.config['UPLOAD_FOLDER'], uoc_filename)
				uoc_file.save(uoc_path)
				uploaded['uoc'] = uoc_path
			else:
				# Cleanup TG files
				for p in tg_paths:
					if os.path.exists(p): os.remove(p)
				flash('UoC file must be PDF or DOCX.', 'error')
				return redirect(url_for('index'))
		elif uoc_code:
			uploaded['uoc_code'] = uoc_code
		else:
			# Cleanup TG files
			for p in tg_paths:
				if os.path.exists(p): os.remove(p)
			flash('Upload a UoC file or enter UoC code.', 'error')
			return redirect(url_for('index'))

		# Industry Context (optional)
		industry_context = request.form.get('industry_context', '').strip()
		if industry_context:
			uploaded['industry_context'] = industry_context

		# Publisher Name (optional)
		publisher_name = request.form.get('publisher_name', '').strip() or None
		if publisher_name:
			uploaded['publisher_name'] = publisher_name

		# Document Branding (logo + theme)
		doc_logo = request.files.get('doc_logo')
		primary_color_raw = request.form.get('doc_primary_color', '').strip()
		secondary_color_raw = request.form.get('doc_secondary_color', '').strip()
		branding_profile = None

		if (doc_logo and doc_logo.filename != '') or primary_color_raw or secondary_color_raw:
			logo_url = None
			if doc_logo and doc_logo.filename != '':
				if allowed_image_file(doc_logo.filename):
					logo_filename = f"_{secure_filename(doc_logo.filename)}"
					logo_path = os.path.join(app.config['UPLOAD_FOLDER'], logo_filename)
					doc_logo.save(logo_path)
					# Upload to S3
					s3_result = upload_file_to_s3(logo_path)
					if s3_result and isinstance(s3_result, dict):
						logo_url = s3_result.get('signedRequest') # Use presigned URL instead of clean URL
						try:
							os.remove(logo_path)
						except Exception as e:
							logging.warning(f"Failed to remove local logo file: {e}")
					else:
						logging.warning("S3 upload failed, using local logo path")
						logo_url = logo_path
				else:
					flash('Logo must be an image file.', 'error')

			theme = {
				'primary': primary_color_raw or '#157AC2',
				'secondary': secondary_color_raw or '#0F2230'
			}
			branding_profile = create_branding_profile(
				name='Document Specific Branding',
				logo_path=logo_url,
				theme=theme,
				is_default=False
			)
			if branding_profile:
				uploaded['branding_profile'] = branding_profile

		session['uploaded'] = uploaded

		# Create document and processing run records in DB
		doc_id_created = None
		try:
			# Use the first TG filename for the document record name, or a default
			first_tg_path = uploaded.get('trainer_guide')[0] if uploaded.get('trainer_guide') else None
			doc_name = os.path.basename(first_tg_path or uploaded.get('uoc') or 'document')
			doc_type = 'trainer_guide' if uploaded.get('trainer_guide') else 'uoc'

			# For DB storage_path, join multiple TGs with a delimiter
			storage_path = ";".join(uploaded.get('trainer_guide')) if isinstance(uploaded.get('trainer_guide'), list) else uploaded.get('trainer_guide')
			if not storage_path:
				storage_path = uploaded.get('uoc')

			branding_profile_id = uploaded.get('branding_profile', {}).get('id') if uploaded.get('branding_profile') else None
			user_id = get_current_user_id()
			uploaded['user_id'] = str(user_id) if user_id else None

			uploaded['request_host_url'] = get_base_url()
			
			doc = create_document(
				doc_name,
				doc_type,
				storage_path,
				file_hash=None,
				uploaded_by=user_id,
				branding_profile_id=branding_profile_id,
				uoc_code=uploaded.get('uoc_code') or check_uoc_code, # Use extracted code if not provided
				publisher_name=uploaded.get('publisher_name'),
			)

			if not doc:
				logging.error("Failed to create document record")
				raise Exception("Failed to create document record")

			doc_id_created = str(doc.get('id'))
			uploaded['document_id'] = doc_id_created
			session['uploaded'] = uploaded
			logging.info(f"Document created id={uploaded['document_id']}")

			# Keep a durable copy of the assessor guide. The uploads/ working
			# copies are removed once the pipeline finishes, but the rectified
			# Word document is generated on demand long afterwards.
			archive_source_document(doc_id_created, uploaded.get('trainer_guide') or [])

			pr = create_processing_run(uploaded['document_id'], pipeline_version=None, executed_by=None)
			logging.info("create_processing_run returned: %s", pr)
			if not pr:
				logging.error("Failed to create processing run")
				raise Exception("Failed to create processing run")

			pr_id = pr.get('id') if isinstance(pr, dict) else None
			logging.info("processing run id raw: %s", pr_id)
			uploaded['processing_run_id'] = str(pr_id) if pr_id is not None else None
			session['uploaded'] = uploaded
			logging.info("Uploaded dict after processing_run assignment: %s", uploaded)

			ae = create_agent_execution(pr.get('id'), 'eapc_agent', execution_order=0, status='completed')
			logging.info("create_agent_execution returned: %s", ae)
			if ae:
				uploaded['agent_execution_id'] = str(ae.get('id'))
				session['uploaded'] = uploaded
				logging.info(f"Agent execution created id={uploaded['agent_execution_id']}")

			log_activity(
				user_id=user_id,
				event_type='document_upload',
				document_id=uploaded['document_id'],
				metadata={'document_name': doc_name, 'document_type': doc_type}
			)
			# Lock credit, then start background processing and return immediately
			has_credit, job_id, credit_error = check_and_lock_credit(str(user_id), str(doc_id_created))
			if not has_credit:
				delete_document_cascade(doc_id_created)
				return jsonify({'success': False, 'error': credit_error or "Insufficient credits"}), 402

			logging.info(f"Credit locked. Validation Job ID: {job_id}")

			input_state = InputState(
				uoc_file_path=uploaded.get('uoc'),
				uoc_code=uploaded.get('uoc_code') or check_uoc_code,
				tg_file_path=uploaded['trainer_guide'],
				industry_context=uploaded.get('industry_context'),
				document_id=uploaded.get('document_id'),
				processing_run_id=uploaded.get('processing_run_id')
			)

			# Capture IP and User device info for background thread logging
			client_ip = request.remote_addr
			user_agent = request.headers.get('User-Agent')

			thread = threading.Thread(
				target=_run_graph_background,
				args=(app, dict(uploaded), job_id, input_state, client_ip, user_agent),
				daemon=True
			)
			thread.start()

			flash('Files uploaded. Processing started...', 'success')
			return jsonify({'success': True, 'job_id': job_id, 'doc_id': doc_id_created})

		except Exception as e:
			logging.error(f"Failed to create document/processing run or processing failed: {e}")
			if doc_id_created:
				logging.warning(f"Rolling back document {doc_id_created} due to error.")
				delete_document_cascade(doc_id_created)

			return jsonify({'success': False, 'error': str(e)}), 500

	except Exception as e:
		logging.error(f"Upload error: {e}")
		flash('Error during upload.', 'error')
		return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/job_status/<job_id>')
@login_required
def job_status(email, job_id):
    try:
        session_db = SessionLocal()
        job = session_db.query(ValidationJob).filter(
            ValidationJob.id == uuid.UUID(job_id)
        ).first()
        session_db.close()

        if not job:
            return jsonify({'status': 'not_found'}), 404

        if job.status == 'SUCCESS':
            return jsonify({'status': 'completed', 'doc_id': str(job.document_id)})
        elif job.status == 'FAILED':
            error = _background_job_errors.get(str(job_id), 'Processing failed')
            return jsonify({'status': 'failed', 'error': error})
        else:
            return jsonify({'status': 'pending'})
    except Exception as e:
        logging.error(f"Error checking job status {job_id}: {e}")
        return jsonify({'status': 'error', 'error': str(e)}), 500


@app.route('/api/rectify_uoc', methods=['POST'])
@login_required
def rectify_uoc(email):
    try:
        user_id = get_current_user_id()
        uoc_code = request.form.get('uoc_code', '').strip()
        tg_files = request.files.getlist('trainer_guide')
        uoc_file = request.files.get('uoc')

        if not uoc_code:
             return jsonify({'success': False, 'error': 'UOC code is required for rectification'}), 400

        # Find the latest document and its processing run
        session_db = SessionLocal()
        latest_doc = session_db.query(Document).filter(
            Document.uploaded_by == user_id,
            func.upper(Document.uoc_code) == uoc_code.upper()
        ).order_by(Document.uploaded_at.desc()).first()

        if not latest_doc:
            session_db.close()
            return jsonify({'success': False, 'error': f'No existing assessment found for UOC {uoc_code}'}), 404

        latest_pr = session_db.query(ProcessingRun).filter(
            ProcessingRun.document_id == latest_doc.id
        ).order_by(ProcessingRun.executed_at.desc()).first()

        if not latest_pr:
            session_db.close()
            return jsonify({'success': False, 'error': f'No processing history found for UOC {uoc_code}'}), 404

        # Get prior assessment results
        prior_assessment = get_combined_agent_outputs(latest_pr.id)
        session_db.close()

        # Save new trainer guide files
        tg_paths = []
        for tg_file in tg_files:
            if tg_file and tg_file.filename != '':
                tg_filename = f"rectify_{secure_filename(tg_file.filename)}"
                tg_path = os.path.join(app.config['UPLOAD_FOLDER'], tg_filename)
                tg_file.save(tg_path)
                tg_paths.append(tg_path)

        # Save UOC file if provided, else use existing path from latest_doc
        uoc_path = None
        if uoc_file and uoc_file.filename != '':
            uoc_filename = f"rectify_{secure_filename(uoc_file.filename)}"
            uoc_path = os.path.join(app.config['UPLOAD_FOLDER'], uoc_filename)
            uoc_file.save(uoc_path)
        else:
            # Note: storage_path might contain multiple files for TG, but for UOC it's usually just one.
            # However, Document model stores storage_path which could be TG path.
            # We'll just assume uoc_file is needed or uoc_code is enough if the latest_doc has uoc_extraction
            pass

        # Handle Branding
        doc_logo = request.files.get('doc_logo')
        primary_color_raw = request.form.get('doc_primary_color', '').strip()
        secondary_color_raw = request.form.get('doc_secondary_color', '').strip()
        branding_profile = None

        if (doc_logo and doc_logo.filename != '') or primary_color_raw or secondary_color_raw:
            logo_url = None
            if doc_logo and doc_logo.filename != '':
                if allowed_image_file(doc_logo.filename):
                    logo_filename = f"_{secure_filename(doc_logo.filename)}"
                    logo_path = os.path.join(app.config['UPLOAD_FOLDER'], logo_filename)
                    doc_logo.save(logo_path)
                    s3_result = upload_file_to_s3(logo_path)
                    if s3_result and isinstance(s3_result, dict):
                        logo_url = s3_result.get('signedRequest')
                        try:
                            os.remove(logo_path)
                        except Exception as e:
                            logging.warning(f"Failed to remove local logo file: {e}")
                    else:
                        logging.warning("S3 upload failed, using local logo path")
                        logo_url = logo_path
                else:
                    return jsonify({'success': False, 'error': 'Logo must be an image file.'}), 400

            theme = {
                'primary': primary_color_raw or '#157AC2',
                'secondary': secondary_color_raw or '#0F2230'
            }
            branding_profile = create_branding_profile(
                name='Document Specific Branding',
                logo_path=logo_url,
                theme=theme,
                is_default=False
            )

        branding_profile_id = branding_profile.get('id') if branding_profile else None
        
        # Create new document and processing run for the rectification version
        doc_name = os.path.basename(tg_paths[0]) if tg_paths else f"Rectification_{uoc_code}"
        storage_path = ";".join(tg_paths)

        publisher_name_rectify = request.form.get('publisher_name', '').strip() or None
        new_doc = create_document(
            doc_name, 'trainer_guide', storage_path,
            uploaded_by=user_id, uoc_code=uoc_code,
            branding_profile_id=branding_profile_id,
            publisher_name=publisher_name_rectify,
        )
        new_doc_id = str(new_doc.get('id'))
        archive_source_document(new_doc_id, tg_paths)
        new_pr = create_processing_run(new_doc_id)
        new_pr_id = str(new_pr.get('id'))

        # Prepare InputState for LangGraph
        input_state = InputState(
            uoc_file_path=uoc_path, # might be None if only code provided
            uoc_code=uoc_code,
            tg_file_path=tg_paths,
            industry_context=request.form.get('industry_context', ''),
            document_id=new_doc_id,
            processing_run_id=new_pr_id,
            is_rectification=True,
            prior_assessment=prior_assessment,
            extracted_uoc_json_output=latest_doc.uoc_extraction
        )

        # Lock credit and start background processing
        has_credit, job_id, credit_error = check_and_lock_credit(str(user_id), new_doc_id)
        if not has_credit:
            delete_document_cascade(new_doc_id)
            return jsonify({'success': False, 'error': credit_error or "Insufficient credits"}), 402

        uploaded_data = {
            'document_id': new_doc_id,
            'processing_run_id': new_pr_id,
            'uoc': uoc_path,
            'trainer_guide': tg_paths,
            'uoc_code': uoc_code,
            'industry_context': request.form.get('industry_context', ''),
            'user_id': str(user_id) if user_id else None,
            # Use public HTTPS base URL from APP_BASE_URL env var (not the local Flask IP)
            'request_host_url': get_base_url()
        }

        client_ip = request.remote_addr
        user_agent = request.headers.get('User-Agent')

        thread = threading.Thread(
            target=_run_graph_background,
            args=(app, uploaded_data, job_id, input_state, client_ip, user_agent),
            daemon=True
        )
        thread.start()

        return jsonify({'success': True, 'job_id': job_id, 'doc_id': new_doc_id})

    except Exception as e:
        logging.error(f"Error in rectify_uoc: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/process_documents')
@login_required
def process_documents(email):
    uploaded = session.get('uploaded')
    logging.info("session['uploaded'] at process_documents start: %s", uploaded)
    if not uploaded:
        return jsonify(success=False, error='No uploaded files found.'), 400

    user_id = get_current_user_id()
    doc_id = uploaded.get('document_id')
    
    if not doc_id:
        return jsonify(success=False, error='Document ID not found in session.'), 400

    # Ensure document record exists in database (recreate if cascade deleted during credit error)
    session_db = SessionLocal()
    doc_record = None
    if doc_id:
        try:
            doc_record = session_db.query(Document).filter(Document.id == uuid.UUID(doc_id)).first()
        except Exception:
            doc_record = None
    session_db.close()

    if not doc_record:
        tg_paths = uploaded.get('trainer_guide')
        first_tg_path = tg_paths[0] if isinstance(tg_paths, list) and tg_paths else (tg_paths or uploaded.get('uoc'))
        doc_name = os.path.basename(first_tg_path or 'document')
        doc_type = 'trainer_guide' if tg_paths else 'uoc'
        storage_path = ";".join(tg_paths) if isinstance(tg_paths, list) else (tg_paths or uploaded.get('uoc'))
        branding_profile_id = uploaded.get('branding_profile', {}).get('id') if uploaded.get('branding_profile') else None

        new_doc = create_document(
            doc_name,
            doc_type,
            storage_path,
            uploaded_by=user_id,
            branding_profile_id=branding_profile_id,
            uoc_code=uploaded.get('uoc_code'),
            publisher_name=uploaded.get('publisher_name'),
        )
        if not new_doc:
            return jsonify(success=False, error='Failed to recreate document record.'), 500

        doc_id = str(new_doc.get('id'))
        uploaded['document_id'] = doc_id
        
        pr = create_processing_run(doc_id, pipeline_version=None, executed_by=None)
        if pr:
            uploaded['processing_run_id'] = str(pr.get('id'))
            ae = create_agent_execution(pr.get('id'), 'eapc_agent', execution_order=0, status='completed')
            if ae:
                uploaded['agent_execution_id'] = str(ae.get('id'))
        
        session['uploaded'] = uploaded

    # Lock credit and start background processing
    has_credit, job_id, error_msg = check_and_lock_credit(str(user_id), str(doc_id))
    
    if not has_credit:
        logging.warning(f"Insufficient credits for user {user_id}: {error_msg}")
        return jsonify(success=False, error=error_msg or "Insufficient credits"), 402
        
    logging.info(f"Credit locked. Validation Job ID: {job_id}")

    from utils.Tools import normalize_trainer_guide_paths
    tg_paths = normalize_trainer_guide_paths(uploaded.get('trainer_guide'))
    if not tg_paths:
        return jsonify(
            success=False,
            error='Trainer Guide file not found on the server. Please re-upload your Trainer Guide and try again.'
        ), 400
    uploaded['trainer_guide'] = tg_paths

    input_state = InputState(
        uoc_file_path=uploaded.get('uoc'),
        uoc_code=uploaded.get('uoc_code'),
        tg_file_path=tg_paths,
        industry_context=uploaded.get('industry_context'),
        document_id=doc_id,
        processing_run_id=uploaded.get('processing_run_id')
    )

    client_ip = request.remote_addr
    user_agent = request.headers.get('User-Agent')

    # Start background thread (same as upload_files flow)
    thread = threading.Thread(
        target=_run_graph_background,
        args=(app, dict(uploaded), job_id, input_state, client_ip, user_agent),
        daemon=True
    )
    thread.start()

    return jsonify({'success': True, 'job_id': job_id, 'doc_id': doc_id})


# Branding endpoints
@app.route('/branding_profiles', methods=['GET'])
def list_branding_profiles_route():
    profiles = list_branding_profiles()
    return jsonify(success=True, profiles=profiles), 200


@app.route('/branding_profiles/<profile_id>', methods=['GET'])
def get_branding_profile_route(profile_id): 
    profile = get_branding_profile(profile_id)
    if profile:
        return jsonify(success=True, profile=profile), 200
    return jsonify(success=False, error='Branding profile not found'), 404




    
    
    
@app.route('/view_results', methods=['GET'])
def view_results():
    result = session.get('results')
    print(result)
    if not result:
        flash('No results found.', 'error')
        return redirect(url_for('index'))
    return render_template('results.html', results=result)

@app.route('/profile-page')
@login_required
def profile_page(user_email):
    """Render the profile view page (read-only)"""
    # Debug logging for cookies
    access_token = request.cookies.get('access_token')
    refresh_token = request.cookies.get('refresh_token')
    logging.info(f"Profile Page Access: email={user_email}, has_access_token={access_token is not None}, has_refresh_token={refresh_token is not None}")
    
    return render_template('profile.html')

@app.route('/edit-profile')
@login_required
def edit_profile_page(user_email):
    """Render the edit profile page"""
    return render_template('edit_profile.html')


@app.route('/change-password')
@login_required
def change_password(user_email):
    """Render the change password page"""
    return render_template('change_password.html')

@app.route('/api/report', methods=['GET'])
@login_required
def get_user_documents(user_email):
    """Get all documents for the current user with pagination support"""
    try:
        user = get_user_by_email(user_email)
        if not user:
            return jsonify({'error': 'User not found'}), 404
        
        # Get query parameters for filtering
        status_filter = request.args.get('status', '').lower()
        uoc_filter = request.args.get('uoc_code', '')
        # page = int(request.args.get('page', 1)) # Pagination not fully implemented in original logic either
        # per_page = int(request.args.get('per_page', 10))
        
        user_id = str(user['id'])
        role_obj = get_role_by_id(user.get('role_id'))
        user_role = role_obj.get('slug') if role_obj else 'user'
        is_admin = user_role.lower() in ['admin', 'administrator', 'super_admin']
        
        session = SessionLocal()
        try:
            # Build dynamic query
            query = session.query(
                Document.id,
                Document.document_name,
                Document.document_type,
                Document.uoc_code,
                Document.unit_title,
                Document.storage_path,
                Document.status,
                func.coalesce(DocumentVersion.report_version, 1).label('version'),
                Document.uploaded_at,
                BrandingProfile.name.label('branding_name'),
                func.count(func.distinct(ProcessingRun.id)).label('processing_runs_count'),
                func.max(ProcessingRun.executed_at).label('last_processed'),
                func.count(func.distinct(case((ProcessingRun.status == 'completed', ProcessingRun.id), else_=None))).label('completed_runs'),
                func.count(func.distinct(case((ProcessingRun.status == 'failed', ProcessingRun.id), else_=None))).label('failed_runs')
            ).outerjoin(
                BrandingProfile, Document.branding_profile_id == BrandingProfile.id
            ).outerjoin(
                ProcessingRun, Document.id == ProcessingRun.document_id
            )

            if not is_admin:
                query = query.filter(Document.uploaded_by == uuid.UUID(user_id))

            # Add filters
            if status_filter:
                query = query.filter(func.lower(Document.status) == status_filter)
            
            if uoc_filter:
                query = query.filter(Document.uoc_code == uoc_filter)
        
            query = query.outerjoin(DocumentVersion, Document.id == DocumentVersion.document_id)
            query = query.group_by(
                Document.id, Document.document_name, Document.document_type, 
                Document.uoc_code, Document.unit_title, Document.storage_path, 
                Document.status, DocumentVersion.report_version, Document.uploaded_at, BrandingProfile.name
            ).order_by(desc(Document.uploaded_at))
            
            results = query.all()
            
            documents = []
            for row in results:
                doc = {
                    'id': str(row.id),
                    'document_name': row.document_name,
                    'document_type': row.document_type,
                    'uoc_code': row.uoc_code,
                    'unit_title': row.unit_title,
                    'storage_path': row.storage_path,
                    'status': row.status,
                    'version': row.version,
                    'uploaded_at': row.uploaded_at.isoformat() if row.uploaded_at else None,
                    'branding_name': row.branding_name,
                    'processing_runs_count': row.processing_runs_count,
                    'last_processed': row.last_processed.isoformat() if row.last_processed else None,
                    'completed_runs': row.completed_runs,
                    'failed_runs': row.failed_runs
                }
                documents.append(doc)
            
            # Calculate stats
            stats = {
                'total': len(documents),
                'completed': len([d for d in documents if d['status'] == 'completed']),
                'processing': len([d for d in documents if d['status'] == 'processing']),
                'failed': len([d for d in documents if d['status'] == 'failed']),
                'pending': len([d for d in documents if d['status'] == 'pending'])
            }
            unique_uoc_codes = list(set([d['uoc_code'] for d in documents if d.get('uoc_code')]))
            
            return jsonify({
                'success': True,
                'documents': documents,
                'stats': stats,
                'unique_uoc_codes': sorted(unique_uoc_codes), 
                'total_count': len(documents)
            }), 200
            
        finally:
            session.close()
                
    except Exception as e:
        logging.error(f"Error fetching documents: {str(e)}")
        import traceback
        logging.error(traceback.format_exc())
        return jsonify({'error': 'Failed to fetch documents'}), 500

@app.route('/api/report/<document_id>/details', methods=['GET'])
@login_required
def get_document_details(user_email, document_id):
    """Get detailed information about a specific document"""
    try:
        user = get_user_by_email(user_email)
        if not user:
            return jsonify({'error': 'User not found'}), 404
        
        user_id = str(user['id'])
        role_obj = get_role_by_id(user.get('role_id'))
        user_role = role_obj.get('slug') if role_obj else 'user'
        is_admin = user_role.lower() in ['admin', 'administrator', 'super_admin']
        
        session = SessionLocal()
        try:
            doc_query = session.query(Document, DocumentVersion.report_version).outerjoin(
                DocumentVersion, Document.id == DocumentVersion.document_id
            ).outerjoin(BrandingProfile).join(User, Document.uploaded_by == User.id).filter(
                Document.id == uuid.UUID(document_id)
            )
            if not is_admin:
                doc_query = doc_query.filter(Document.uploaded_by == uuid.UUID(user_id))
            
            res = doc_query.first()
            
            if not res:
                return jsonify({'error': 'Document not found'}), 404
            
            doc, report_version = res
            
            branding_name = doc.branding_profile.name if doc.branding_profile else None
            branding_theme = doc.branding_profile.theme if doc.branding_profile else None
            
            uploader = doc.uploader
            
            document = {
                'id': str(doc.id),
                'document_name': doc.document_name,
                'document_type': doc.document_type,
                'storage_path': doc.storage_path,
                'status': doc.status,
                'version': report_version or 1,
                'uploaded_at': doc.uploaded_at.isoformat() if doc.uploaded_at else None,
                'branding_name': branding_name,
                'branding_theme': branding_theme,
                'uploader_email': uploader.email if uploader else None,
                'uploader_first_name': uploader.first_name if uploader else None,
                'uploader_last_name': uploader.last_name if uploader else None
            }
            
            runs = session.query(ProcessingRun).filter(
                ProcessingRun.document_id == uuid.UUID(document_id)
            ).order_by(desc(ProcessingRun.executed_at)).all()
            
            processing_runs = []
            for run in runs:
                executor_email = None
                if run.executed_by:
                    executor = session.query(User).get(run.executed_by)
                    if executor:
                        executor_email = executor.email

                processing_runs.append({
                    'id': str(run.id),
                    'pipeline_version': run.pipeline_version,
                    'status': run.status,
                    'executed_at': run.executed_at.isoformat() if run.executed_at else None,
                    'completed_at': run.completed_at.isoformat() if run.completed_at else None,
                    'error_message': run.error_message,
                    'executor_email': executor_email
                })
            
            return jsonify({
                'success': True,
                'document': document,
                'processing_runs': processing_runs
            }), 200
        finally:
            session.close()
                
    except Exception as e:
        logging.error(f"Error fetching document details: {str(e)}")
        import traceback
        logging.error(traceback.format_exc())
        return jsonify({'error': 'Failed to fetch document details'}), 500


@app.route('/api/report/<document_id>', methods=['DELETE'])
@login_required
def delete_document_route(user_email, document_id):
    """Delete a specific document and all its associations"""
    try:
        user = get_user_by_email(user_email)
        if not user:
            return jsonify({'error': 'User not found'}), 404
        
        user_id = str(user['id'])
        role_obj = get_role_by_id(user.get('role_id'))
        user_role = role_obj.get('slug') if role_obj else 'user'
        is_admin = user_role.lower() in ['admin', 'administrator', 'super_admin']
        
        session = SessionLocal()
        try:
            doc = session.query(Document).filter(Document.id == uuid.UUID(document_id)).first()
            
            if not doc:
                return jsonify({'error': 'Document not found'}), 404
            
            if not is_admin and str(doc.uploaded_by) != user_id:
                return jsonify({'error': 'Unauthorized to delete this document'}), 403
            
            try:
                refund_document_credit(document_id)
            except Exception as refund_error:
                logging.error(f"Credit refund failed for {document_id}: {refund_error}")

            log_audit(
                user_id=user_id,
                action_type='DOCUMENT_DELETE',
                description=f"User deleted document: {doc.document_name}",
                ip_address=get_client_ip(),
                user_agent=request.headers.get('User-Agent'),
                metadata={'document_id': str(document_id), 'document_name': doc.document_name}
            )

            log_activity(
                user_id=uuid.UUID(user_id),
                event_type='document_deletion',
                document_id=None,
                metadata={
                    'document_id': str(document_id),
                    'document_name': doc.document_name, 
                    'deleted_by': user_email
                }
            )
            
            try:
                delete_document_cascade(document_id)
            except Exception as cascade_error:
                logging.error(f"Cascade deletion failed for {document_id}: {cascade_error}")
                return jsonify({'success': False, 'error': f'Database deletion failed: {str(cascade_error)}'}), 500
            
            return jsonify({
                'success': True,
                'message': 'Document and all associated data deleted successfully'
            }), 200
            
        finally:
            session.close()
                
    except Exception as e:
        logging.error(f"Error deleting document {document_id}: {str(e)}")
        import traceback
        logging.error(traceback.format_exc())
        return jsonify({'error': f'Failed to delete document: {str(e)}'}), 500


@app.route('/api/report/<document_id>/processing-runs/<run_id>/agents', methods=['GET'])
@login_required
def get_processing_run_agents(user_email, document_id, run_id):
    """Get agent executions for a specific processing run"""
    try:
        user = get_user_by_email(user_email)
        if not user:
            return jsonify({'error': 'User not found'}), 404
        
        user_id = str(user['id'])
        role_obj = get_role_by_id(user.get('role_id'))
        user_role = role_obj.get('slug') if role_obj else 'user'
        is_admin = user_role.lower() in ['admin', 'administrator', 'super_admin']
        
        session = SessionLocal()
        try:
            exists_query = session.query(Document).join(ProcessingRun).filter(
                Document.id == uuid.UUID(document_id),
                ProcessingRun.id == uuid.UUID(run_id)
            )
            if not is_admin:
                exists_query = exists_query.filter(Document.uploaded_by == uuid.UUID(user_id))
            
            exists = exists_query.first()
            
            if not exists:
                return jsonify({'error': 'Processing run not found or access denied'}), 404
            
            agents = session.query(AgentExecution).filter(
                AgentExecution.processing_run_id == uuid.UUID(run_id)
            ).order_by(AgentExecution.execution_order.asc()).all()
            
            agent_list = []
            for agent in agents:
                agent_list.append({
                    'id': str(agent.id),
                    'agent_key': agent.agent_key,
                    'execution_order': agent.execution_order,
                    'status': agent.status,
                    'error_message': agent.error_message,
                    'retry_count': agent.retry_count,
                    'model_used': agent.model_used,
                    'started_at': agent.started_at.isoformat() if agent.started_at else None,
                    'completed_at': agent.completed_at.isoformat() if agent.completed_at else None,
                    'created_at': agent.created_at.isoformat() if agent.created_at else None
                })
            
            return jsonify({
                'success': True,
                'agents': agent_list
            }), 200
        finally:
            session.close()
                
    except Exception as e:
        logging.error(f"Error fetching agent executions: {str(e)}")
        import traceback
        logging.error(traceback.format_exc())
        return jsonify({'error': 'Failed to fetch agent executions'}), 500


@app.route('/reports')
@login_required
def documents_page(user_email):
    """Render the documents management page"""
    user = get_user_by_email(user_email)
    if not user:
        flash("User not found", "error")
        return redirect(url_for("login"))
    
    fn = (user.get('first_name') or '').strip()
    ln = (user.get('last_name') or '').strip()
    full_name = ' '.join([p for p in [fn, ln] if p and p.lower() != 'none']).strip() or user_email
    
    return render_template('documents.html', user=full_name)


@app.route('/api/document/<document_id>/agent-data', methods=['GET'])
@login_required
def get_agent_data(user_email, document_id):
    """Fetch agent data for a specific document from multiple tables"""
    user = get_user_by_email(user_email)
    if not user:
        return jsonify({'error': 'User not found'}), 404

    user_id = str(user['id'])
    role_obj = get_role_by_id(user.get('role_id'))
    user_role = role_obj.get('slug') if role_obj else 'user'
    is_admin = user_role.lower() in ['admin', 'administrator', 'super_admin']

    session = SessionLocal()
    try:
        # Check document and fetch with branding profile
        doc_query = session.query(Document).outerjoin(BrandingProfile).filter(Document.id == uuid.UUID(document_id))
        if not is_admin:
            doc_query = doc_query.filter(Document.uploaded_by == uuid.UUID(user_id))
        
        doc = doc_query.first()

        if not doc:
            return jsonify({'error': 'Document not found or access denied'}), 404

        # Get latest processing run
        pr = session.query(ProcessingRun).filter(
            ProcessingRun.document_id == uuid.UUID(document_id)
        ).order_by(desc(ProcessingRun.executed_at)).first()
        
        if not pr:
            return jsonify({'error': 'No processing run found for this document'}), 404

        processing_run_id = str(pr.id)
        response_data = get_combined_agent_outputs(processing_run_id)
        
        # Enrich branding data
        branding_info = {}
        if doc.branding_profile:
            bp = doc.branding_profile
            branding_info = {
                'id': str(bp.id),
                'name': bp.name,
                'logo_path': bp.logo_path,
                'theme': bp.theme,
                'is_default': bp.is_default
            }

        doc_version = session.query(DocumentVersion).filter(DocumentVersion.document_id == doc.id).first()
        report_version = doc_version.report_version if doc_version else 1

        doc_info = {
            'id': str(doc.id),
            'document_name': doc.document_name,
            'document_type': doc.document_type,
            'uoc_code': doc.uoc_code,
            'unit_title': doc.unit_title,
            'status': doc.status,
            'version': report_version,
            'uploaded_at': doc.uploaded_at.isoformat() if doc.uploaded_at else None,
            'branding': branding_info
        }

        return jsonify({
            'success': True,
            'documents': doc_info,
            'data': response_data
        })
    except Exception as e:
        logging.error(f"Error getting agent data: {str(e)}")
        return jsonify({'error': str(e)}), 500
    finally:
        session.close()


@app.route('/api/user/activity', methods=['GET'])
@login_required
def get_user_activity(user_email):
    """Get recent activity logs for the current user"""
    session = SessionLocal()
    try:
        user = get_user_by_email(user_email)
        user_id = str(user['id'])
        limit = int(request.args.get('limit', 10))
        
        logs = session.query(AuditLog, Document.document_name).outerjoin(
            Document, AuditLog.document_id == Document.id
        ).filter(
            (AuditLog.user_id == uuid.UUID(user_id)) | (Document.uploaded_by == uuid.UUID(user_id))
        ).order_by(desc(AuditLog.created_at)).limit(limit).all()
        
        activities = []
        for log, doc_name in logs:
            activities.append({
                'id': str(log.id),
                'event_type': log.event_type,
                'description': f"{log.event_type.replace('_', ' ').capitalize()} for {doc_name or 'system'}",
                'document_name': doc_name,
                'timestamp': log.created_at.isoformat() if log.created_at else None,
                'metadata': log.metadata_json
            })
            
        return jsonify({'success': True, 'activities': activities}), 200
    except Exception as e:
        logging.error(f"Error fetching user activity: {str(e)}")
        return jsonify({'error': 'Failed to fetch activity logs'}), 500
    finally:
        session.close()


@app.route("/api/assessment/update-item", methods=["POST"])
@login_required
def update_assessment_item_route(user_email):
    """
    Permanent API for updating specific assessment rows.
    """
    try:
        data = request.get_json()
        doc_id = data.get("doc_id")
        section = data.get("section")
        item_id = data.get("id")
        item_index = data.get("item_index")
        update_data = data.get("data")
        
        if isinstance(item_index, str):
            try:
                if item_index.startswith('[') and item_index.endswith(']'):
                    item_index = json.loads(item_index)
            except (json.JSONDecodeError, ValueError):
                pass
        
        if not all([doc_id, section, item_id, update_data]):
            # item_index can be None for non-nested items
            if not all([doc_id, section, item_id, update_data]):
                return jsonify(success=False, error="Missing required parameters"), 400
            
        user = get_user_by_email(user_email)
        if not user:
            return jsonify(success=False, error="User not found"), 404
            
        success, error = update_assessment_item(doc_id, section, item_id, update_data, str(user['id']), item_index)
        
        if not success:
            return jsonify(success=False, error=error or "Update failed"), 500
            
        return jsonify(success=True, message="Item updated successfully")
        
    except Exception as e:
        logging.error(f"Error in update_assessment_item_route: {str(e)}")
        import traceback
        logging.error(traceback.format_exc())
        return jsonify(success=False, error=str(e)), 500

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5001))
    app.run(debug=True, host='0.0.0.0', port=port)
























































