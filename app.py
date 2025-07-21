import os
import uuid
import logging
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, session, make_response ,jsonify
from werkzeug.utils import secure_filename
from utils.State import InputState
from main import graph
import json ,jwt
import re
from dotenv import load_dotenv 
import datetime
from utils.Tools import generate_jwt_token,login_required 

load_dotenv()

# Flask Setup
app = Flask(__name__, template_folder='Templeats')
app.secret_key = os.environ.get("SESSION_SECRET", "dev-secret-key-change-in-production")

# Upload Config
UPLOAD_FOLDER = 'uploads'
ALLOWED_EXTENSIONS = {'pdf', 'docx'}
MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16MB


app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = MAX_CONTENT_LENGTH
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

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
        expires = datetime.datetime.utcnow() + datetime.timedelta(hours=1)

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

        session['uploaded'] = uploaded
        flash('Files uploaded. Processing started...', 'success')
        res=process_documents()
        
        return res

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
        tg_file_path=uploaded['trainer_guide']
    )

    try:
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
























































