import os
import uuid
import logging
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
from utils.user_service import create_user, get_role_by_id, update_user_password, validate_email, validate_password, get_user_by_email,get_role_by_name, verify_password
from utils.token_service import create_tokens, validate_access_token, refresh_access_token, revoke_token_by_access_token, revoke_token_by_refresh_token
from utils.database import execute_update, init_db_pool 
from werkzeug.security import generate_password_hash
from playwright.async_api import async_playwright
import asyncio 
from flask_limiter import Limiter
from flask_limiter.errors import RateLimitExceeded
from utils.branding_service import create_branding_profile, list_branding_profiles, get_branding_profile
from utils.persistence import create_agent_execution, create_document, create_processing_run


load_dotenv()

# Flask Setup
app = Flask(__name__, template_folder='Templeats')
app.secret_key = os.environ.get("SESSION_SECRET", "dev-secret-key-change-in-production")
from flask import Flask
from flask_cors import CORS
# app = Flask(__name__)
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

limiter.init_app(app)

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
    # Continue app startup even if migrations fail (you may want to change this behavior)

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
        role_name = role.get('name') if role else None

        token_user_data = {
            'id': str(user_data['id']),
            'email': user_data['email'],
            'role': role_name,
            'first_name': user_data.get('first_name'),
            'last_name': user_data.get('last_name')
        }

        access_token, refresh_token, token_info = create_tokens(
            user_id=str(user_data['id']),
            user_data=token_user_data,
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )

        expires = datetime.datetime.utcnow() + datetime.timedelta(minutes=15)  # Access token expiry
        refresh_expires = datetime.datetime.utcnow() + datetime.timedelta(days=7)  # Refresh token expiry

        response = jsonify({
            'success': True,
            'message': 'Login successful',
            'redirect': url_for('dashboard')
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
        "last_name": "Doe"
        "status": "active"  # optional
        "role": "user"      # optional
    }
    
    Returns:
        JSON response with success status and user data or error message
    """
    if request.method == 'GET':
        return render_template('register.html')
    
    try:
        # Get JSON data
        if not request.is_json:
            return jsonify({'error': 'Content-Type must be application/json'}), 400
        
        data = request.get_json()
        
        email = data.get('email', '').strip().lower()
        password = data.get('password', '')
        first_name = data.get('first_name', '').strip()
        last_name = data.get('last_name', '').strip()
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

        role = get_role_by_name(role_name)
        if not role:
            return jsonify({'error': f'Invalid role: {role_name}'}), 400
        

        success, user, error_message = create_user(
            email=email,
            password=password,
            first_name=first_name or None,
            last_name=last_name or None,
            status=status,
            role_id=role['id']
        )
        
        if not success:
            status_code = 409 if error_message and 'already exists' in error_message.lower() else 400
            return jsonify({'error': error_message}), status_code

        token_user_data = {
            'id': str(user.get('id')),
            'email': user.get('email'),
            'role': role['name'],
            'first_name': user.get('first_name'),
            'last_name': user.get('last_name')
        }

        access_token, refresh_token, token_info = create_tokens(
            user_id=str(user.get('id')),
            user_data=token_user_data,
            ip_address=request.remote_addr,
            user_agent=request.headers.get('User-Agent')
        )

        expires = datetime.datetime.utcnow() + datetime.timedelta(minutes=15)  # Access token expiry
        refresh_expires = datetime.datetime.utcnow() + datetime.timedelta(days=7)  # Refresh token expiry

        response = jsonify({
            'success': True,
            'message': 'User registered successfully',
            'user': {
                'id': user.get('id'),
                'email': user.get('email'),
                'first_name': user.get('first_name'),
                'last_name': user.get('last_name'),
                'status': user.get('status'),
                'role': role['name'],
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


@app.route('/refresh-token', methods=['POST'])
def refresh_token():
    """
    Refresh access token using refresh token
    """
    try:
        refresh_token = request.cookies.get('refresh_token')
        
        if not refresh_token:
            return jsonify({'error': 'Refresh token not found'}), 401
        
        from utils.token_service import validate_refresh_token
        is_valid, token_record, error = validate_refresh_token(refresh_token)
        
        if not is_valid:
            return jsonify({'error': error or 'Invalid refresh token'}), 401
        
        from utils.user_service import get_user_by_id
        user = get_user_by_id(token_record['user_id'])
        if not user:
            return jsonify({'error': 'User not found'}), 404
        
        role = get_role_by_id(user.get('role_id'))
        role_name = role.get('name') if role else None
        
        token_user_data = {
            'id': str(user['id']),
            'email': user['email'],
            'role': role_name,
            'first_name': user.get('first_name'),
            'last_name': user.get('last_name')
        }
        
        success, new_access_token, error_msg, old_access_token = refresh_access_token(
            refresh_token,
            token_user_data
        )
        
        if not success:
            return jsonify({'error': error_msg or 'Failed to refresh token'}), 401
        
        expires = datetime.datetime.utcnow() + datetime.timedelta(minutes=15)
        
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
 
        from utils.token_service import revoke_all_user_tokens
        revoke_all_user_tokens(user['id'])
        
        response = jsonify({
            "success": True,
            "message": "Password updated successfully. Please login again."
        })
        response.set_cookie(
            "access_token",
            "",
            expires=0,
            httponly=True,
            samesite="Lax"
        )
        response.set_cookie(
            "refresh_token",
            "",
            expires=0,
            httponly=True,
            samesite="Lax"
        )

        return response, 200

    except Exception as e:
        logging.error(f"Update password error: {str(e)}")
        return jsonify({'error': 'Failed to update password'}), 500
    
def get_current_user_id():
    from utils.token_service import validate_access_token
    
    access_token = request.cookies.get("access_token")
    if not access_token:
        return None

    try:
        is_valid, payload, error = validate_access_token(access_token)
        if is_valid:
            return payload.get("id")
        return None
    except Exception as e:
        print("Token Error:", e)
        return None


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
            "role": role.get("name"),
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

    execute_update(
        """
        UPDATE users
        SET first_name = COALESCE(%s, first_name),
            last_name = COALESCE(%s, last_name)
        WHERE id = %s
        """,
        (first_name, last_name, user["id"])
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
def update_json():
    req = request.get_json()
    path = req.get("path")
    value = req.get("value")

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
	from utils.token_service import validate_access_token
	
	access_token = request.cookies.get('access_token')
	if access_token:
		is_valid, payload, error = validate_access_token(access_token)
		if is_valid:
			email = payload.get('sub')
	
	user = get_user_by_email(email)
	full_name = f"{user.get('first_name', '')} {user.get('last_name', '')}".strip() if user else email
	results = session.get('results') 
	return render_template('assessment.html', results=results ,user=full_name)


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

    async def generate_pdf(html_content):
        styled_html = f"""
        <html>
        <head>
            <style>
                @page {{
                    margin: 30px 25px 40px 25px;
                    page-break-before: always;
                }}
                .page {{
                    position: relative;
                    min-height: 98vh;
                    box-sizing: border-box;
                    page-break-before: always;
                }}
                .page-number {{
                    font-size: 6px;
                    visibility:hidden;
                }}
                body {{
                    font-family: Arial, sans-serif;
                    margin: 20px;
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
            await page.set_content(styled_html)
            pdf_bytes = await page.pdf(format="A4",landscape=True, print_background=True)
            await browser.close()
            return pdf_bytes

    pdf_data = asyncio.run(generate_pdf(html_content))

    response = make_response(pdf_data)
    response.headers["Content-Type"] = "application/pdf"
    response.headers["Content-Disposition"] = "attachment; filename=report.pdf"
    return response


@app.route('/upload_files', methods=['POST'])
def upload_files():
    try:
        tg_file = request.files.get('trainer_guide')
        if not tg_file or tg_file.filename == '':
            flash('Trainer Guide file is required.', 'error')
            return redirect(url_for('index'))
        if not allowed_file(tg_file.filename):
            flash('Trainer Guide must be PDF or DOCX.', 'error')
            return redirect(url_for('index'))

        # Save Trainer Guide
        tg_filename = f"{uuid.uuid4()}_{secure_filename(tg_file.filename)}"
        tg_path = os.path.join(app.config['UPLOAD_FOLDER'], tg_filename)
        tg_file.save(tg_path)

        uploaded = {'trainer_guide': tg_path}

        # UoC File or Code
        uoc_file = request.files.get('uoc')
        uoc_code = request.form.get('uoc_code', '').strip()

        if uoc_file and uoc_file.filename != '':
            if allowed_file(uoc_file.filename):
                uoc_filename = f"{uuid.uuid4()}_{secure_filename(uoc_file.filename)}"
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
        primary_color = request.form.get('doc_primary_color', '').strip() or '#3498db'
        secondary_color = request.form.get('doc_secondary_color', '').strip() or '#2ecc71'
        branding_profile = None
        if doc_logo and doc_logo.filename != '':
            if allowed_image_file(doc_logo.filename):
                logo_filename = f"{uuid.uuid4()}_{secure_filename(doc_logo.filename)}"
                logo_path = os.path.join(app.config['UPLOAD_FOLDER'], logo_filename)
                doc_logo.save(logo_path)
                uploaded['doc_logo'] = logo_path
            else:
                flash('Logo must be an image file.', 'error')
                # return redirect(url_for('index'))

        if (doc_logo and doc_logo.filename != '') or primary_color or secondary_color:
            theme = {'primary': primary_color, 'secondary': secondary_color}
            branding_profile = create_branding_profile(name='Default Branding', logo_path=uploaded.get('doc_logo'), theme=theme, is_default=False)
            if branding_profile:
                uploaded['branding_profile'] = branding_profile

        session['uploaded'] = uploaded

        # Create document and processing run records in DB
        try:
            doc_name = os.path.basename(uploaded.get('trainer_guide') or uploaded.get('uoc') or 'document')
            doc_type = 'trainer_guide' if uploaded.get('trainer_guide') else 'uoc'
            branding_profile_id = uploaded.get('branding_profile', {}).get('id') if uploaded.get('branding_profile') else None

            doc = create_document(
                doc_name,
                doc_type,
                uploaded.get('trainer_guide') or uploaded.get('uoc'),
                file_hash=None,
                uploaded_by=None,
                branding_profile_id=branding_profile_id
            )

            if not doc:
                logging.error("Failed to create document record")
            else:
                uploaded['document_id'] = str(doc.get('id'))
                session['uploaded'] = uploaded
                logging.info(f"Document created id={uploaded['document_id']}")

                pr = create_processing_run(uploaded['document_id'], pipeline_version=None, executed_by=None)
                logging.info("create_processing_run returned: %s", pr)
                if not pr:
                    logging.error("Failed to create processing run")
                else:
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
        except Exception as e:
            logging.error(f"Failed to create document/processing run: {e}")

        flash('Files uploaded. Processing started...', 'success')
        res=process_documents()
        logging.info("process_documents result: %s", res)
        logging.info("session['uploaded'] before redirect: %s", session.get('uploaded'))
        
        return redirect(url_for('assessment')) 
        # return res

    except Exception as e:
        logging.error(f"Upload error: {e}")
        flash('Error during upload.', 'error')
        return redirect(url_for('index'))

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
        session_clear()
        result = graph.invoke(input_state)
        output = json.loads(result["eapc_agent_output"])
        output2=json.loads(result["fs_agent_output"])
        output3=json.loads(result["pe_agent_output"])
        output4=json.loads(result["ke_agent_output"])
        output5=json.loads(result["ac_agent_output"])
       

        res= {
            "validation_mapping": output["validation_mapping"],
            "foundation_skills_mapping": output2["foundation_skills_mapping"],
            "performance_evidence_validation": output3["performance_evidence_validation"],
            "knowledge_evidence_validation": output4["knowledge_evidence_validation"],
            "assessment_conditions_validation": output5["assessment_conditions_validation"]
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


@app.route("/summary", methods=["GET"])
def get_summary():
    try:
        with open(COMPLIANCE_VALIDATOR, "r", encoding="utf-8") as f:
            data = json.load(f)
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    

@app.route("/mapping", methods=["GET"])
def get_mapping():
    try:
        with open(MAPPING_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

    
    
    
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

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
























































