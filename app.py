import os
import uuid
import base64
import requests
import logging
import imghdr
from fastapi import logger
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, session, make_response ,jsonify ,Response
from werkzeug.utils import secure_filename
from utils.State import InputState
from main import graph
import json ,jwt
import re
from dotenv import load_dotenv 
import datetime
from utils.Tools import generate_jwt_token,login_required, safe_agent, update_json_section
from utils.s3_service import upload_file_to_s3, get_presigned_url
from utils.user_service import create_user, get_role_by_id, update_user_password, validate_email, validate_password, get_user_by_email,get_role_by_name, verify_password, get_current_user_id,get_user_by_id, get_all_roles, get_organization_by_name, get_role_by_slug
from utils.token_service import create_tokens, validate_access_token, refresh_access_token, revoke_token_by_access_token, revoke_token_by_refresh_token,validate_refresh_token,revoke_all_user_tokens
from utils.database import execute_update, init_db_pool ,get_db_connection
from werkzeug.security import generate_password_hash
from playwright.async_api import async_playwright
import asyncio 
from flask_limiter import Limiter
from flask_limiter.errors import RateLimitExceeded
from utils.branding_service import create_branding_profile, list_branding_profiles, get_branding_profile
from utils.persistence import create_agent_execution, create_document, create_processing_run
from flask import Flask
from flask_cors import CORS
from utils.persistence import log_activity, persist_agent_output, get_combined_agent_outputs
from utils.assessment_service import update_assessment_item
from modules.credit_system import credit_bp, check_and_lock_credit, deduct_credit_success, mark_job_failed, get_wallet, finalize_credit_transaction
from modules.admin import admin_bp
from demo import demo_bp

load_dotenv()

# Flask Setup
app = Flask(__name__, template_folder='Templeats')
app.secret_key = os.environ.get("SESSION_SECRET", "dev-secret-key-change-in-production")
# app = Flask(__name__)
# Register Blueprints
app.register_blueprint(credit_bp, url_prefix='/api/credits')
app.register_blueprint(demo_bp, url_prefix='/demo')
app.register_blueprint(admin_bp)  # Admin blueprint (includes /admin prefix)

CORS(
    app,
    origins=[
        "http://192.168.0.103:5000"
    ],
    supports_credentials=True
)

app.config['RATELIMIT_HEADERS_ENABLED'] = True

def get_client_ip():
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr

def is_api_request(): 
    ct = (request.headers.get("Content-Type") or "")
    accept = (request.headers.get("Accept") or "")
    return (
        request.is_json
        or "application/json" in accept
        or "multipart/form-data" in ct
        or request.headers.get("X-Requested-With") == "XMLHttpRequest"
    )

limiter = Limiter(
    key_func=get_client_ip,
    default_limits=["200 per day", "50 per hour"]
)

# limiter.init_app(app)

@app.errorhandler(RateLimitExceeded)
def rate_limit_handler(e):
    if is_api_request():
        return jsonify({"error": "Too many requests. Please try again later."}), 429
    flash("Too many requests. Please wait a few minutes and try again.", "error")
    return redirect(url_for("login")), 429

# Upload Config
UPLOAD_FOLDER = 'uploads'
ALLOWED_EXTENSIONS = {'pdf', 'docx'}
MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16MB


app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = MAX_CONTENT_LENGTH
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

init_db_pool()

# Run database migrations automatically on startup
# try:
#     from migrations.migrate import MigrationRunner
#     migration_runner = MigrationRunner()
#     if migration_runner.run_migrations():
#         logging.info("Database migrations completed successfully")
#     else:
#         logging.warning("Some database migrations may have failed. Check logs for details.")
# except Exception as e:
#     logging.error(f"Error running database migrations: {str(e)}")
#     # Continue app startup even if migrations fail (you may want to change this behavior)

# raw_users = os.getenv("USERS", "")
# JWT_SECRET_KEY = os.getenv('JWT_SECRET_KEY')
# USERS = {}

# try:
#     users_list = json.loads(raw_users)
#     USERS = {}
#     for user in users_list:
#         USERS[user["email"].strip().lower()] = {
#             "password": user["password"].strip(),
#             "first_name": user["first_name"].strip(),
#             "last_name": user["last_name"].strip()
#         }
# except json.JSONDecodeError:
#     USERS = {}
    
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
@limiter.limit("5 per minute; 10 per hour", methods=['POST'])
def login():
    if request.method == 'GET':
        return render_template('login.html')

    try:
        if request.is_json:
            data = request.get_json()
            email = data.get('email', '').strip().lower()
            password = data.get('password', '')
        else:
            email = request.form.get('email', '').strip().lower()
            password = request.form.get('password', '')

        if not email or not password:
            return jsonify({'error': 'Email and password are required'}), 400

        is_valid, user_data = verify_password(email, password)

        if not is_valid:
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
    
    
@app.route('/register', methods=['GET', 'POST'])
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
    }
    
    Returns:
        JSON response with success status and user data or error message
    """
    if request.method == 'GET':
        roles = get_all_roles()
        return render_template('register.html', roles=roles)
    
    try:
        # Get JSON data
        if not request.is_json:
            return jsonify({'error': 'Content-Type must be application/json'}), 400
        
        data = request.get_json()
        
        email = data.get('email', '').strip().lower()
        password = data.get('password', '')
        first_name = data.get('first_name', '').strip()
        last_name = data.get('last_name', '').strip()
        phone = data.get('phone', '')
        status = data.get('status', 'active')
        role_name = data.get('role', 'user')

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
        

        # Get default organization
        default_org = get_organization_by_name('360 rto')
        organization_id = str(default_org['id']) if default_org else None
      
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
            organization_id=organization_id
        )
        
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

        expires = datetime.datetime.utcnow() + datetime.timedelta(minutes=43800)  # Access token expiry
        refresh_expires = datetime.datetime.utcnow() + datetime.timedelta(days=7)  # Refresh token expiry

        response = jsonify({
            'success': True,
            'message': 'User registered successfully',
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

    return jsonify({
        "success": True,
        "data": {
            "id": user["id"],
            "email": user["email"],
            "first_name": user["first_name"],
            "last_name": user["last_name"],
            "role": role.get("slug"),
            "phone": user.get("phone"), 
            "status": user["status"],
            "created_at": user["created_at"]
        }
    }), 200
    
    
@app.route("/update_profile", methods=["PUT"])
@login_required
def update_profile(user_email):
    user = get_user_by_email(user_email)
    if not user:
        return jsonify({"success": False, "message": "User not found"}), 404

    data = request.get_json()
    first_name = data.get("first_name")
    last_name = data.get("last_name")
    phone = data.get("phone") 

    execute_update(
        """
        UPDATE users
        SET first_name = COALESCE(%s, first_name),
            last_name = COALESCE(%s, last_name),
            phone      = COALESCE(%s, phone)
        WHERE id = %s
        """,
        (first_name, last_name,phone, user["id"])
    )

    return jsonify({
        "success": True,
        "message": "Profile updated successfully"
    }), 200
    
    
@app.route('/dashboard')
@login_required
def dashboard(user_email):
    user = get_user_by_email(user_email)

    if not user:
        flash("User not found", "error")
        return redirect(url_for("login"))

    full_name = f"{user.get('first_name', '')} {user.get('last_name', '')}".strip()

    response = make_response(
        render_template(
            'index.html',
            user=full_name or user_email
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
	with open("./validator.json") as f:
		data = json.load(f)
 
	return jsonify(data)

@app.route("/save-validator", methods=["POST"])
def save_validator():
    try:
        data = request.get_json()
 
        if os.path.exists("validator.json"):
            with open("validator.json", "r", encoding="utf-8") as f:
                try:
                    existing_data = json.load(f)
                except json.JSONDecodeError:
                    existing_data = {}
        else:
            existing_data = {}
 
        if "validator_info" not in existing_data or not isinstance(existing_data["validator_info"], list):
            existing_data["validator_info"] = []
  
        identifier = data.get("id")

        if identifier:
            updated = False
            for idx, item in enumerate(existing_data["validator_info"]):
                if item.get("id") == identifier:
                    existing_data["validator_info"][idx] = data
                    updated = True
                    break
            if not updated:
                existing_data["validator_info"].append(data)
        else:
            # If no id provided, just append
            existing_data["validator_info"].append(data)

        # Save back to file
        with open("validator.json", "w", encoding="utf-8") as f:
            json.dump(existing_data, f, indent=4, ensure_ascii=False)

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

    if not doc_id:
        # Fallback to legacy logic if doc_id is missing (for other potential uses)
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

    user = get_user_by_email(email)
    if not user:
        return jsonify(success=False, error="User not found"), 404
    
    return jsonify(success=False, error="Legacy /update-json is deprecated. Use /api/assessment/update-item"), 400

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
    full_name = f"{user.get('first_name', '')} {user.get('last_name', '')}".strip() if user else email

    role_obj = get_role_by_id(user.get('role_id'))
    user_role = role_obj.get('slug') if role_obj else 'user'

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if user_role.lower() in ['admin', 'administrator', 'super_admin']:
                cur.execute("SELECT id, branding_profile_id FROM documents WHERE id = %s", (doc_id,))
            else:
                cur.execute("SELECT id, branding_profile_id FROM documents WHERE id = %s AND uploaded_by = %s", (doc_id, user_id))
            
            row = cur.fetchone()
            if not row:
                flash('Document not found or access denied.', 'error')
                return redirect(url_for('documents_page'))

            document_id, branding_profile_id = row

            branding_profile = None
            if branding_profile_id:
                branding_profile = get_branding_profile(str(branding_profile_id))
                if branding_profile and isinstance(branding_profile.get('theme'), str):
                    try:
                        branding_profile['theme'] = json.loads(branding_profile['theme'])
                    except:
                        branding_profile['theme'] = {}

            cur.execute("SELECT id FROM processing_runs WHERE document_id = %s ORDER BY executed_at DESC LIMIT 1", (doc_id,))
            row = cur.fetchone()
            if not row:
                flash('No processing run found for this document.', 'error')
                return redirect(url_for('documents_page'))

            processing_run_id = str(row[0])

            results = get_combined_agent_outputs(processing_run_id)

    return render_template('assessment.html', results=results, user=full_name, branding=branding_profile, document_id=doc_id, role=user_role)

@app.route('/clear_session')
def session_clear():
    cleared_data = {}

    # Files to clear
    files_to_clear = ["./combined.json", "./validator.json"]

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
            if file_path.endswith("validator.json"):
                json.dump({}, f, indent=4)
            else:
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


def delete_document_cascade(document_id):
    """
    Safely deletes a document and all associated records (processing runs, agent executions)
    and cleans up physical files to ensure rollback atomicity.
    """
    try:
        logging.info(f"Initiating rollback for document {document_id}")
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT storage_path FROM documents WHERE id = %s", (document_id,))
                row = cur.fetchone()
                if row and row[0]:
                    try:
                        if os.path.exists(row[0]):
                            os.remove(row[0])
                            logging.info(f"Deleted physical file: {row[0]}")
                    except Exception as e:
                        logging.error(f"Failed to delete file {row[0]} during rollback: {e}")

                cur.execute("""
                    DELETE FROM agent_executions 
                    WHERE processing_run_id IN (
                        SELECT id FROM processing_runs WHERE document_id = %s
                    )
                """, (document_id,))
                
                cur.execute("DELETE FROM processing_runs WHERE document_id = %s", (document_id,))
                
                cur.execute("DELETE FROM documents WHERE id = %s", (document_id,))
                
                conn.commit()
                logging.info(f"Rollback successful for document {document_id}")
                
    except Exception as e:
        logging.error(f"Critical error during rollback for document {document_id}: {e}")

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

        tg_file = request.files.get('trainer_guide')
        if not tg_file or tg_file.filename == '':
            flash('Trainer Guide file is required.', 'error')
            return redirect(url_for('index'))
        if not allowed_file(tg_file.filename):
            flash('Trainer Guide must be PDF or DOCX.', 'error')
            return redirect(url_for('index'))

        # Save Trainer Guide
        tg_filename = f"{secure_filename(tg_file.filename)}"
        tg_path = os.path.join(app.config['UPLOAD_FOLDER'], tg_filename)
        tg_file.save(tg_path)

        uploaded = {'trainer_guide': tg_path}

        # UoC File or Code
        uoc_file = request.files.get('uoc')
        uoc_code = request.form.get('uoc_code', '').strip()

        if uoc_file and uoc_file.filename != '':
            if allowed_file(uoc_file.filename):
                uoc_filename = f"{secure_filename(uoc_file.filename)}"
                uoc_path = os.path.join(app.config['UPLOAD_FOLDER'], uoc_filename)
                uoc_file.save(uoc_path)
                uploaded['uoc'] = uoc_path
            else:
                flash('UoC file must be PDF or DOCX.', 'error')
                return redirect(url_for('index'))
        elif uoc_code:
            uploaded['uoc_code'] = uoc_code
        else:
            flash('Upload a UoC file or enter UoC code.', 'error')
            return redirect(url_for('index'))

        # Industry Context (optional)
        industry_context = request.form.get('industry_context', '').strip()
        if industry_context:
            uploaded['industry_context'] = industry_context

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
                'primary': primary_color_raw or '#157ac2', 
                'secondary': secondary_color_raw or '#0f2230'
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
            doc_name = os.path.basename(uploaded.get('trainer_guide') or uploaded.get('uoc') or 'document')
            doc_type = 'trainer_guide' if uploaded.get('trainer_guide') else 'uoc'
            branding_profile_id = uploaded.get('branding_profile', {}).get('id') if uploaded.get('branding_profile') else None
            user_id = get_current_user_id()

            doc = create_document(
                doc_name,
                doc_type,
                uploaded.get('trainer_guide') or uploaded.get('uoc'),
                file_hash=None,
                uploaded_by=user_id,
                branding_profile_id=branding_profile_id,
                uoc_code=uploaded.get('uoc_code'),
            )

            if not doc:
                logging.error("Failed to create document record")
                raise Exception("Failed to create document record")
            
            doc_id_created = str(doc.get('id'))
            uploaded['document_id'] = doc_id_created
            session['uploaded'] = uploaded
            logging.info(f"Document created id={uploaded['document_id']}")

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

            ae = create_agent_execution(pr.get('id'), 'eapc_agent', {}, execution_order=0, status='completed')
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

            # Start Processing
            flash('Files uploaded. Processing started...', 'success')
            res=process_documents()
            
            if isinstance(res, tuple):
                status_code = res[1]
                if status_code != 200:
                    raise Exception(f"Processing failed with status {status_code}")
            
            return redirect(url_for('assessment', doc_id=uploaded.get('document_id')))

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

@app.route('/process_documents')
def process_documents():
    uploaded = session.get('uploaded')
    logging.info("session['uploaded'] at process_documents start: %s", uploaded)
    if not uploaded:
        return jsonify(success=False, error='No uploaded files found.'), 400

    logging.info("uploaded.get('processing_run_id') = %s", uploaded.get('processing_run_id'))

    input_state = InputState(
        uoc_file_path=uploaded.get('uoc'),
        uoc_code=uploaded.get('uoc_code'),
        tg_file_path=uploaded['trainer_guide'],
        industry_context=uploaded.get('industry_context'),
        document_id=uploaded.get('document_id'),
        processing_run_id=uploaded.get('processing_run_id')
    )
    
    try:
        initial_state = dict(input_state)
    except Exception:
        initial_state = {
            "uoc_file_path": uploaded.get('uoc'),
            "uoc_code": uploaded.get('uoc_code'),
            "tg_file_path": uploaded.get('trainer_guide'),
            "industry_context": uploaded.get('industry_context'),
            "document_id": uploaded.get('document_id'),
            "processing_run_id": uploaded.get('processing_run_id'),
        }
    logging.info("initial_state prepared for graph.invoke: %s", initial_state)
    logging.info("processing_run_id in initial_state: %s", initial_state.get('processing_run_id'))

    try:
        user_id = get_current_user_id()
        doc_id = uploaded.get('document_id')
        
        has_credit, job_id, error_msg = check_and_lock_credit(str(user_id), str(doc_id))
        
        if not has_credit:
            logging.warning(f"Insufficient credits for user {user_id}: {error_msg}")
            return jsonify(success=False, error=error_msg or "Insufficient credits"), 402
            
        logging.info(f"Credit locked. Validation Job ID: {job_id}")
        
        session_clear()
        
        try:
            result = graph.invoke(input_state)
            finalize_credit_transaction(job_id, success=bool(result))
            if not result:
                 logging.warning(f"Graph returned empty result for job {job_id}")
                 
        except Exception as graph_error:
            finalize_credit_transaction(job_id, success=False)
            logging.error(f"Graph execution failed for job {job_id}: {graph_error}")
            raise graph_error

        uoc_title = result.get("uoc_title")
        if uoc_title:
            uploaded["uoc_title"] = uoc_title
            session["uploaded"] = uploaded
            if uploaded.get("document_id"):
                try:
                    execute_update(
                        "UPDATE documents SET unit_title = %s WHERE id = %s",
                        (uoc_title, uploaded["document_id"])
                    )
                except Exception as e:
                    logging.error(f"Failed to update unit_title for document {uploaded.get('document_id')}: {e}")
        
        uoc_code_extracted = result.get("uoc_code")
        if uoc_code_extracted and not uploaded.get('uoc_code'):
            uploaded["uoc_code"] = uoc_code_extracted
            session["uploaded"] = uploaded
            if uploaded.get("document_id"):
                try:
                    execute_update(
                        "UPDATE documents SET uoc_code = %s WHERE id = %s",
                        (uoc_code_extracted, uploaded["document_id"])
                    )
                except Exception as e:
                    logging.error(f"Failed to update uoc_code for document {uploaded.get('document_id')}: {e}")
        
        def safe_json_load(data):
            if isinstance(data, dict):
                return data
            elif isinstance(data, str):
                try:
                    return json.loads(data)
                except json.JSONDecodeError:
                    return {}
            return {}

        output = safe_json_load(result.get("eapc_agent_output"))
        output2 = safe_json_load(result.get("fs_agent_output"))
        output3 = safe_json_load(result.get("pe_agent_output"))
        output4 = safe_json_load(result.get("ke_agent_output"))
        output5 = safe_json_load(result.get("ac_agent_output"))
        output6 = safe_json_load(result.get("cv_agent_output"))
        output7 = safe_json_load(result.get("mapping_agent_output"))
       

        res= {
            "validation_mapping": output["validation_mapping"],
            "foundation_skills_mapping": output2["foundation_skills_mapping"],
            "performance_evidence_validation": output3["performance_evidence_validation"],
            "knowledge_evidence_validation": output4["knowledge_evidence_validation"],
            "assessment_conditions_validation": output5["assessment_conditions_validation"],
            "compliance_validation": output6,
            "mapping_table": output7
        }
        # print("=====================res========>", res)
        session['results'] = res
      

        # Clean up
        for key, path in list(uploaded.items()):
            if isinstance(path, str):
                try:
                    if os.path.exists(path):
                        os.remove(path)
                except Exception as e:
                    logging.warning(f"Failed to remove uploaded file for key '{key}' at path '{path}': {e}")
            else:
                logging.debug(f"Skipping cleanup for key '{key}' - not a filesystem path")

        # return jsonify(success=True, redirect_url=url_for('view_results'))
        # return render_template('results.html', results=result)
        return session['results']
    except Exception as e:
        logging.error(f"Processing failed: {e}")
        return jsonify(success=False, error=str(e)), 500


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
        page = int(request.args.get('page', 1))
        per_page = int(request.args.get('per_page', 10))
        
        user_id = str(user['id'])
        role_obj = get_role_by_id(user.get('role_id'))
        user_role = role_obj.get('slug') if role_obj else 'user'
        is_admin = user_role.lower() in ['admin', 'administrator', 'super_admin']
        
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                # Build dynamic query
                query = """
                    SELECT 
                        d.id,
                        d.document_name,
                        d.document_type,
                        d.uoc_code,
                        d.unit_title,
                        d.storage_path,
                        d.status,
                        d.uploaded_at,
                        bp.name as branding_name,
                        COUNT(DISTINCT pr.id) as processing_runs_count,
                        MAX(pr.executed_at) as last_processed,
                        COUNT(DISTINCT CASE WHEN pr.status = 'completed' THEN pr.id END) as completed_runs,
                        COUNT(DISTINCT CASE WHEN pr.status = 'failed' THEN pr.id END) as failed_runs
                    FROM documents d
                    LEFT JOIN branding_profiles bp ON d.branding_profile_id = bp.id
                    LEFT JOIN processing_runs pr ON d.id = pr.document_id
                """
                params = []
                
                if not is_admin:
                    query += " WHERE d.uploaded_by = %s "
                    params.append(user_id)
                else:
                    query += " WHERE 1=1 "
                
                # Add filters
                if status_filter:
                    query += " AND LOWER(d.status) = %s"
                    params.append(status_filter)
                
                if uoc_filter:
                    query += " AND d.uoc_code = %s"
                    params.append(uoc_filter)
                    
                query += """
                    GROUP BY d.id, d.document_name, d.document_type, d.uoc_code, d.unit_title, d.storage_path, 
                             d.status, d.uploaded_at, bp.name
                    ORDER BY d.uploaded_at DESC
                """
                
                cur.execute(query, params)
                
                columns = [desc[0] for desc in cur.description]
                documents = []
                for row in cur.fetchall():
                    doc = dict(zip(columns, row))
                    doc['id'] = str(doc['id'])
                    if doc['uploaded_at']:
                        doc['uploaded_at'] = doc['uploaded_at'].isoformat()
                    if doc['last_processed']:
                        doc['last_processed'] = doc['last_processed'].isoformat()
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
        
        # Convert UUID to string
        user_id = str(user['id'])
        role_obj = get_role_by_id(user.get('role_id'))
        user_role = role_obj.get('slug') if role_obj else 'user'
        is_admin = user_role.lower() in ['admin', 'administrator', 'super_admin']
        
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                # Get document details
                query = """
                    SELECT 
                        d.id,
                        d.document_name,
                        d.document_type,
                        d.storage_path,
                        d.status,
                        d.uploaded_at,
                        bp.name as branding_name,
                        bp.theme as branding_theme,
                        u.email as uploader_email,
                        u.first_name as uploader_first_name,
                        u.last_name as uploader_last_name
                    FROM documents d
                    LEFT JOIN branding_profiles bp ON d.branding_profile_id = bp.id
                    LEFT JOIN users u ON d.uploaded_by = u.id
                    WHERE d.id = %s
                """
                params = [document_id]
                
                if not is_admin:
                    query += " AND d.uploaded_by = %s"
                    params.append(user_id)
                
                cur.execute(query, params)
                
                row = cur.fetchone()
                if not row:
                    return jsonify({'error': 'Document not found'}), 404
                
                columns = [desc[0] for desc in cur.description]
                document = dict(zip(columns, row))
                
                # Convert UUID to string
                document['id'] = str(document['id'])
                # Convert datetime to string
                if document['uploaded_at']:
                    document['uploaded_at'] = document['uploaded_at'].isoformat()
                
                # Get processing runs
                cur.execute("""
                    SELECT 
                        pr.id,
                        pr.pipeline_version,
                        pr.status,
                        pr.executed_at,
                        pr.completed_at,
                        pr.error_message,
                        u.email as executor_email
                    FROM processing_runs pr
                    LEFT JOIN users u ON pr.executed_by = u.id
                    WHERE pr.document_id = %s
                    ORDER BY pr.executed_at DESC
                """, (document_id,))
                
                columns = [desc[0] for desc in cur.description]
                processing_runs = []
                for row in cur.fetchall():
                    run = dict(zip(columns, row))
                    # Convert UUID to string
                    run['id'] = str(run['id'])
                    if run['executed_at']:
                        run['executed_at'] = run['executed_at'].isoformat()
                    if run['completed_at']:
                        run['completed_at'] = run['completed_at'].isoformat()
                    processing_runs.append(run)
                
                return jsonify({
                    'success': True,
                    'document': document,
                    'processing_runs': processing_runs
                }), 200
                
    except Exception as e:
        logging.error(f"Error fetching document details: {str(e)}")
        import traceback
        logging.error(traceback.format_exc())
        return jsonify({'error': 'Failed to fetch document details'}), 500


@app.route('/api/report/<document_id>/processing-runs/<run_id>/agents', methods=['GET'])
@login_required
def get_processing_run_agents(user_email, document_id, run_id):
    """Get agent executions for a specific processing run"""
    try:
        user = get_user_by_email(user_email)
        if not user:
            return jsonify({'error': 'User not found'}), 404
        
        # Convert UUID to string
        user_id = str(user['id'])
        role_obj = get_role_by_id(user.get('role_id'))
        user_role = role_obj.get('name') if role_obj else 'user'
        is_admin = user_role.lower() in ['admin', 'administrator', 'super_admin']
        
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                # Verify document ownership
                query = """
                    SELECT d.id 
                    FROM documents d
                    INNER JOIN processing_runs pr ON d.id = pr.document_id
                    WHERE d.id = %s AND pr.id = %s
                """
                params = [document_id, run_id]
                
                if not is_admin:
                    query += " AND d.uploaded_by = %s"
                    params.append(user_id)
                
                cur.execute(query, params)
                
                if not cur.fetchone():
                    return jsonify({'error': 'Processing run not found'}), 404
                
                # Get agent executions
                cur.execute("""
                    SELECT 
                        id,
                        agent_key,
                        execution_order,
                        status,
                        raw_response,
                        error_message,
                        retry_count,
                        model_used,
                        started_at,
                        completed_at,
                        created_at
                    FROM agent_executions
                    WHERE processing_run_id = %s
                    ORDER BY execution_order ASC
                """, (run_id,))
                
                columns = [desc[0] for desc in cur.description]
                agents = []
                for row in cur.fetchall():
                    agent = dict(zip(columns, row))
                    # Convert UUID to string
                    agent['id'] = str(agent['id'])
                    # Convert datetime objects
                    for date_field in ['started_at', 'completed_at', 'created_at']:
                        if agent.get(date_field):
                            agent[date_field] = agent[date_field].isoformat()
                    agents.append(agent)
                
                return jsonify({
                    'success': True,
                    'agents': agents
                }), 200
                
    except Exception as e:
        logging.error(f"Error fetching agent executions: {str(e)}")
        import traceback
        logging.error(traceback.format_exc())
        return jsonify({'error': 'Failed to fetch agent executions'}), 500


@app.route('/api/activity', methods=['GET'])
@login_required
def get_user_activity(user_email):
    """Get recent activity for the current user"""
    try:
        user = get_user_by_email(user_email)
        if not user:
            return jsonify({'error': 'User not found'}), 404
        
        limit = request.args.get('limit', 20, type=int)
        
        # Convert UUID to string
        user_id = str(user['id'])
        
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT 
                        al.id,
                        al.event_type,
                        al.metadata,
                        al.created_at,
                        d.document_name,
                        d.id as document_id
                    FROM audit_logs al
                    LEFT JOIN documents d ON al.document_id = d.id
                    WHERE al.user_id = %s OR d.uploaded_by = %s
                    ORDER BY al.created_at DESC
                    LIMIT %s
                """, (user_id, user_id, limit))  # Changed from user['id'] to user_id
                
                columns = [desc[0] for desc in cur.description]
                activities = []
                for row in cur.fetchall():
                    activity = dict(zip(columns, row))
                    # Convert UUID to string
                    activity['id'] = str(activity['id'])
                    if activity.get('document_id'):
                        activity['document_id'] = str(activity['document_id'])
                    if activity['created_at']:
                        activity['created_at'] = activity['created_at'].isoformat()
                    activities.append(activity)
                
                return jsonify({
                    'success': True,
                    'activities': activities
                }), 200
                
    except Exception as e:
        logging.error(f"Error fetching activity: {str(e)}")
        import traceback
        logging.error(traceback.format_exc())
        return jsonify({'error': 'Failed to fetch activity'}), 500

@app.route('/reports')
@login_required
def documents_page(user_email):
    """Render the documents management page"""
    user = get_user_by_email(user_email)
    if not user:
        flash("User not found", "error")
        return redirect(url_for("login"))
    
    full_name = f"{user.get('first_name', '')} {user.get('last_name', '')}".strip()
    
    return render_template('documents.html', user=full_name or user_email)


@app.route('/api/document/<document_id>/agent-data', methods=['GET'])
@login_required
def get_agent_data(user_email, document_id):
	"""Fetch agent data for a specific document from multiple tables"""
	# try:
	user = get_user_by_email(user_email)
	if not user:
		return jsonify({'error': 'User not found'}), 404

	user_id = str(user['id'])
	role_obj = get_role_by_id(user.get('role_id'))
	user_role = role_obj.get('name') if role_obj else 'user'

	with get_db_connection() as conn:
		with conn.cursor() as cur:
			if user_role.lower() in ['admin', 'administrator', 'super_admin']:
				cur.execute("SELECT id FROM documents WHERE id = %s", (document_id,))
			else:
				cur.execute("SELECT id FROM documents WHERE id = %s AND uploaded_by = %s", (document_id, user_id))
			
			if not cur.fetchone():
				return jsonify({'error': 'Document not found or access denied'}), 404

			cur.execute("SELECT id FROM processing_runs WHERE document_id = %s ORDER BY executed_at DESC LIMIT 1", (document_id,))
			row = cur.fetchone()
			if not row:
				return jsonify({'error': 'No processing run found for this document'}), 404

			processing_run_id = str(row[0])
			print(f"Fetching agent data for processing_run_id: {processing_run_id}")

			response_data = get_combined_agent_outputs(processing_run_id)
			
			if 'compliance_validation' in response_data:
				cv = response_data['compliance_validation']
				response_data['compliance_validator_detailed'] = {
					'elements_and_performance_criteria': cv.get('elements_and_performance_criteria'),
					'foundation_skills': cv.get('foundation_skills'),
					'performance_evidence': cv.get('performance_evidence'),
					'knowledge_evidence': cv.get('knowledge_evidence'),
					'assessment_conditions': cv.get('assessment_conditions'),
					'traffic_light_totals': cv.get('traffic_light_totals')
				}
			
			if 'mapping_agent' in response_data:
				response_data['mapping_table_detailed'] = response_data['mapping_agent']

			cur.execute("""
				SELECT d.id, d.document_name, d.document_type, d.uoc_code, d.unit_title, d.status, d.uploaded_at, bp.*
				FROM documents d
				LEFT JOIN branding_profiles bp ON d.branding_profile_id = bp.id
				WHERE d.id = %s
			""", (document_id,))
			row = cur.fetchone()
			documents = None
			if row:
				columns = [desc[0] for desc in cur.description]
				documents = dict(zip(columns, row))
				documents['id'] = str(documents['id'])
				
				if documents.get('logo_path'):
					logo_path = documents['logo_path']
					
					try:
						if 's3.amazonaws.com' in logo_path:
							# S3 URL - fetch and convert
							parts = logo_path.split('.s3.amazonaws.com/')
							if len(parts) > 1:
								object_key = parts[1].split('?')[0]
								active_url = get_presigned_url(object_key)
								if active_url:
									img_response = requests.get(active_url)
									if img_response.status_code == 200:
										img_data = img_response.content
										
										# Detect actual image type
										img_type = imghdr.what(None, h=img_data)
										if img_type:
											mime_types = {
												'jpeg': 'image/jpeg',
												'jpg': 'image/jpeg',
												'png': 'image/png',
												'gif': 'image/gif',
												'bmp': 'image/bmp',
												'webp': 'image/webp',
												'svg': 'image/svg+xml'
											}
											content_type = mime_types.get(img_type, 'image/png')
										else:
											content_type = img_response.headers.get('Content-Type', 'image/png')
										
										base64_data = base64.b64encode(img_data).decode('utf-8')
										documents['logo_path'] = f"data:{content_type};base64,{base64_data}"
										logging.info(f"Converted S3 logo to Base64 with MIME type: {content_type}")
									else:
										documents['logo_path'] = active_url
						
						elif os.path.exists(logo_path):
							# Local file - read and convert
							with open(logo_path, "rb") as image_file:
								img_data = image_file.read()
								
								# Detect actual image type
								img_type = imghdr.what(None, h=img_data)
								if img_type:
									mime_types = {
										'jpeg': 'image/jpeg',
										'jpg': 'image/jpeg',
										'png': 'image/png',
										'gif': 'image/gif',
										'bmp': 'image/bmp',
										'webp': 'image/webp',
										'svg': 'image/svg+xml'
									}
									content_type = mime_types.get(img_type, 'image/png')
								else:
									# Fallback based on file extension
									ext = os.path.splitext(logo_path)[1].lower().replace('.', '')
									content_type = {
										'jpg': 'image/jpeg',
										'jpeg': 'image/jpeg',
										'png': 'image/png',
										'gif': 'image/gif',
										'svg': 'image/svg+xml'
									}.get(ext, 'image/png')
								
								base64_data = base64.b64encode(img_data).decode('utf-8')
								documents['logo_path'] = f"data:{content_type};base64,{base64_data}"
								logging.info(f"Converted local logo to Base64 with MIME type: {content_type}")
					
					except Exception as e:
						logging.error(f"Error converting logo to Base64: {e}")

				if documents['uploaded_at']:
					documents['uploaded_at'] = documents['uploaded_at'].isoformat()

			return jsonify({'success': True, 'data': response_data, 'documents': documents}), 200

# @app.route('/clear_session')
# def clear_session():
#     session.clear()
#     flash('Session cleared.', 'success')
#     return redirect(url_for('index'))

# @app.errorhandler(413)
# def file_too_large(e):
#     flash('File too large (max 16MB).', 'error')
#     return redirect(url_for('index'))

# @app.errorhandler(500)
# def server_error(e):
#     flash('Internal server error.', 'error')
#     return redirect(url_for('index'))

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
    app.run(debug=True, host='0.0.0.0', port=5000)
























































