import os
import uuid
import logging
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, session, make_response ,jsonify ,Response
from werkzeug.utils import secure_filename
from utils.State import InputState
from main import graph
import json ,jwt
import re
from dotenv import load_dotenv 
import datetime
from utils.Tools import generate_jwt_token,login_required, safe_agent, update_json_section
from utils.user_service import create_user, validate_email, validate_password, get_user_by_email
from utils.database import init_db_pool 
from playwright.async_api import async_playwright
import asyncio
load_dotenv()

# Flask Setup
app = Flask(__name__, template_folder='Templeats')
app.secret_key = os.environ.get("SESSION_SECRET", "dev-secret-key-change-in-production")
from flask import Flask
from flask_cors import CORS
app = Flask(__name__)
CORS(
    app,
    origins=[
        "http://192.168.0.103:5000"
    ],
    supports_credentials=True
)

# Upload Config
UPLOAD_FOLDER = 'uploads'
ALLOWED_EXTENSIONS = {'pdf', 'docx'}
MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16MB


app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = MAX_CONTENT_LENGTH
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

init_db_pool()

raw_users = os.getenv("USERS", "")
JWT_SECRET_KEY = os.getenv('JWT_SECRET_KEY')
USERS = {}

try:
    users_list = json.loads(raw_users)
    USERS = {}
    for user in users_list:
        USERS[user["email"].strip().lower()] = {
            "password": user["password"].strip(),
            "first_name": user["first_name"].strip(),
            "last_name": user["last_name"].strip()
        }
except json.JSONDecodeError:
    USERS = {}
    
JSON_FILE = "combined.json"
COMPLIANCE_VALIDATOR = os.path.join("TempData", "compliance_validator_output.json")
MAPPING_FILE = os.path.join("TempData", "mapping_agent.json")

# Helpers
def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

# Routes
@app.route('/')
def index():
    token = request.cookies.get('jwt_token')
    if token:
        try:
            jwt.decode(token, JWT_SECRET_KEY, algorithms=["HS256"])
            return redirect(url_for('dashboard'))
        except jwt.ExpiredSignatureError:
            flash("Session expired. Please login again.", "error")
        except jwt.InvalidTokenError:
            flash("Invalid session. Please login again.", "error")

    return redirect(url_for('login'))


@app.route('/login', methods=['POST', 'GET'])
def login():
    if request.method == 'GET':
        return render_template('login.html')

    if request.is_json:
        data = request.get_json()
        email = data.get('email', '').strip().lower()
        password = data.get('password', '')
    else:
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')

    user = USERS.get(email)

    if user and user['password'] == password:
        token = generate_jwt_token(email, user, JWT_SECRET_KEY)
        expires = datetime.datetime.utcnow() + datetime.timedelta(hours=2)

        response = jsonify({'redirect': url_for('dashboard')})
        response.set_cookie(
            key='jwt_token',
            value=token,
            httponly=True,
            # secure=True,
            # samesite='Strict',
            secure=request.is_secure,  # Only true if request is HTTPS
            samesite='Lax',  # More flexible than 'Strict'
            expires=expires
        )
        return response

    return jsonify({'error': 'Invalid credentials'}), 401

@app.route('/register', methods=['POST'])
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
    try:
        # Get JSON data
        if not request.is_json:
            return jsonify({'error': 'Content-Type must be application/json'}), 400
        
        data = request.get_json()
        
        # Extract and validate required fields
        email = data.get('email', '').strip()
        password = data.get('password', '')
        first_name = data.get('first_name', '').strip()
        last_name = data.get('last_name', '').strip()
        status = data.get('status', 'active')
        role = data.get('role', 'user')

        # Validate email
        if not email:
            return jsonify({'error': 'Email is required'}), 400
        
        if not validate_email(email):
            return jsonify({'error': 'Invalid email format'}), 400
        
        # Validate password
        if not password:
            return jsonify({'error': 'Password is required'}), 400
        
        is_valid, error_msg = validate_password(password)
        if not is_valid:
            return jsonify({'error': error_msg}), 400
        
        # Check if user already exists
        existing_user = get_user_by_email(email)
        if existing_user:
            return jsonify({'error': 'User with this email already exists'}), 409
        
        # Create user
        success, user_data, error_message = create_user(
            email=email,
            password=password,
            first_name=first_name if first_name else None,
            last_name=last_name if last_name else None,
            status=status,
            role=role
        )
        
        if success:
            user_for_token = {
                'first_name': user_data.get('first_name'),
                'last_name': user_data.get('last_name')
            }
            token = generate_jwt_token(email, user_for_token, JWT_SECRET_KEY)
            
            response_data = {
                'success': True,
                'message': 'User registered successfully',
                'user': {
                    'id': user_data.get('id'),
                    'email': user_data.get('email'),
                    'first_name': user_data.get('first_name'),
                    'last_name': user_data.get('last_name'),
                    'status': user_data.get('status'),
                    'role': user_data.get('role'),
                    'created_at': user_data.get('created_at').isoformat() if user_data.get('created_at') else None
                },
                'token': token
            }
            
            expires = datetime.datetime.utcnow() + datetime.timedelta(hours=2)
            response = jsonify(response_data)
            response.set_cookie(
                key='jwt_token',
                value=token,
                httponly=True,
                secure=request.is_secure,
                samesite='Lax',
                expires=expires
            )
            
            return response, 201
        else:
            return jsonify({'error': error_message}), 400
            
    except Exception as e:
        error_message = str(e)
        logging.error(f"Registration error: {error_message}")
        import traceback
        logging.error(traceback.format_exc())
        return jsonify({'error': f'An error occurred during registration: {error_message}'}), 500


@app.route('/dashboard')
@login_required
def dashboard(user_email):
    user = USERS.get(user_email)

    full_name = f"{user.get('first_name', '')} {user.get('last_name', '')}".strip() if user else user_email

    response = make_response(render_template('index.html', user=full_name))
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


@app.route('/logout', methods=['POST'])
def logout():
	response = make_response(redirect(url_for('login')))
	response.set_cookie(
		key='jwt_token',
		value='',
		expires=0,
		httponly=True,
		secure=False,
		samesite='Strict'
	)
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
	token = request.cookies.get('jwt_token')
	payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=["HS256"])
	email = payload.get('sub')
	user = USERS.get(email)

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

        session['uploaded'] = uploaded
        flash('Files uploaded. Processing started...', 'success')
        res=process_documents()
        
        return redirect(url_for('assessment')) 
        # return res

    except Exception as e:
        logging.error(f"Upload error: {e}")
        flash('Error during upload.', 'error')
        return redirect(url_for('index'))

@app.route('/process_documents')
def process_documents():
    uploaded = session.get('uploaded')
    if not uploaded:
        return jsonify(success=False, error='No uploaded files found.'), 400

    input_state = InputState(
        uoc_file_path=uploaded.get('uoc'),
        uoc_code=uploaded.get('uoc_code'),
        tg_file_path=uploaded['trainer_guide'],
        industry_context=uploaded.get('industry_context')
    )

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
        for key, path in uploaded.items():
            if key != 'uoc_code' and os.path.exists(path):
                os.remove(path)

        # return jsonify(success=True, redirect_url=url_for('view_results'))
        # return render_template('results.html', results=result)
        return session['results']
    except Exception as e:
        logging.error(f"Processing failed: {e}")
        return jsonify(success=False, error=str(e)), 500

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
























































