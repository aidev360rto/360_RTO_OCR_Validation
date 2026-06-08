import re
import json
import os
import jwt
import datetime
from dotenv import load_dotenv 
from flask import request, redirect, session, url_for, flash, make_response
from functools import wraps
import datetime
from utils.token_service import validate_access_token, refresh_access_token
from utils.user_service import get_user_by_id, get_role_by_id
load_dotenv()


JWT_SECRET_KEY = os.getenv('JWT_SECRET_KEY')


def extract_json_from_response(text):
    """
    Extract JSON from assistant response using multiple patterns
    
    Args:
        text (str): Raw response text
    
    Returns:
        str: Extracted JSON string or None if not found
    """
    
    # Multiple patterns to try
    patterns = [
        r'```json\s*(\{.*?\})\s*```',  # JSON in code blocks
        r'(\{\s*"validation_mapping".*?\})',  # Direct JSON with validation_mapping
        r'(\{[^{}]*"validation_mapping"[^{}]*(?:\{[^{}]*\}[^{}]*)*\})',  # More flexible pattern
        r'(\{.*?"validation_mapping".*?\})'  # Very broad pattern
    ]
    
    for pattern in patterns:
        match = re.search(pattern, text, re.DOTALL | re.IGNORECASE)
        if match:
            extracted = match.group(1)
            # Clean up common formatting issues
            extracted = re.sub(r'^```json|```$', '', extracted.strip())
            return extracted
    
    # If no pattern matches, try to find any JSON-like structure
    json_match = re.search(r'(\{.*\})', text, re.DOTALL)
    if json_match:
        return json_match.group(1)
    
    return None


def load_uoc_sections(file_path):
    with open(file_path, 'r') as f:
        data = json.load(f)

    # Initialize variables for each section
    elements_and_performance_criteria = None
    foundation_skills = None
    performance_evidence = None
    knowledge_evidence = None
    assessment_conditions = None

    # Assign values to the variables based on keys
    for section, content in data.items():
        if section == 'elements_and_performance_criteria':
            elements_and_performance_criteria = content
        elif section == 'foundation_skills':
            foundation_skills = content
        elif section == 'performance_evidence':
            performance_evidence = content
        elif section == 'knowledge_evidence':
            knowledge_evidence = content
        elif section == 'assessment_conditions':
            assessment_conditions = content
        else:
            print(f"Unknown section found: {section}")

    return {
        "elements_and_performance_criteria": elements_and_performance_criteria,
        "foundation_skills": foundation_skills,
        "performance_evidence": performance_evidence,
        "knowledge_evidence": knowledge_evidence,
        "assessment_conditions": assessment_conditions
    }
    
    
def generate_jwt_token(email, user, jwt_secret_key):
    payload = {
        "id": user.get("id"),
        "sub": email,
        "first_name": user.get("first_name"),
        "last_name": user.get("last_name"),
        "role": user.get("role"),
        "exp": datetime.datetime.utcnow() + datetime.timedelta(days=1)
    }

    return jwt.encode(payload, jwt_secret_key, algorithm="HS256")



def login_required(f):
	@wraps(f)
	def decorated_function(*args, **kwargs):
		access_token = request.cookies.get('access_token')
		refresh_token = request.cookies.get('refresh_token')

		if not access_token: 
			if refresh_token:
				try:
					is_valid, token_record, error = validate_refresh_token(refresh_token)
					if is_valid: 
						user = get_user_by_id(token_record['user_id'])

						if not user or user.get('status') != 'active':
							flash("Account is inactive. Please contact admin.", "error")
							return redirect(url_for('login'))
   
   
						if user:
							role = get_role_by_id(user.get('role_id'))
							role_slug = role.get('slug') if role else None

							token_user_data = {
								'id': str(user['id']),
								'email': user['email'],
								'role': role_slug,
								'first_name': user.get('first_name'),
								'last_name': user.get('last_name')
							}

							success, new_access_token, error_msg, old_token = refresh_access_token(
								refresh_token,
								token_user_data
							)

							if success:
								response = make_response(f(user['email'], *args, **kwargs))
								expires = datetime.datetime.utcnow() + datetime.timedelta(minutes=43800)
								response.set_cookie(
									key='access_token',
									value=new_access_token,
									httponly=True,
									secure=request.is_secure,
									samesite='Lax',
									expires=expires
								)
								return response
				except Exception as e:
					pass

			flash("You must be logged in to access this page.", "error")
			return redirect(url_for('login'))

		is_valid, payload, error = validate_access_token(access_token)

		if not is_valid:
			if refresh_token:
				try:
					from utils.token_service import validate_refresh_token
					is_valid_refresh, token_record, refresh_error = validate_refresh_token(refresh_token)
					if is_valid_refresh:
						user = get_user_by_id(token_record['user_id'])
						if user:
							role = get_role_by_id(user.get('role_id'))
							role_slug = role.get('slug') if role else None

							token_user_data = {
								'id': str(user['id']),
								'email': user['email'],
								'role': role_slug,
								'first_name': user.get('first_name'),
								'last_name': user.get('last_name')
							}

							success, new_access_token, error_msg, old_token = refresh_access_token(
								refresh_token,
								token_user_data
							)

							if success:
								from flask import make_response
								response = make_response(f(user['email'], *args, **kwargs))
								expires = datetime.datetime.utcnow() + datetime.timedelta(minutes=43800)
								response.set_cookie(
									key='access_token',
									value=new_access_token,
									httponly=True,
									secure=request.is_secure,
									samesite='Lax',
									expires=expires
								)
								return response
				except Exception as e:
					pass

			flash("Session expired. Please login again.", "error")
			return redirect(url_for('login'))

		email = payload.get('sub')
		if not email:
			flash("Invalid token. Please login.", "error")
			return redirect(url_for('login'))

		return f(email, *args, **kwargs)
	return decorated_function

def safe_agent(result, key, name):
    """Try to parse one agent output; return dict or error"""
    try:
        return json.loads(result[key])
    except KeyError:
        return {"error": f"Processing..........."}
    except Exception as e:
        return {"error": str(e)}


def update_json_section():
    json_file_path = "json.json"
    session_results = session.get("results")

    if not session_results:
        return False

    if os.path.exists(json_file_path):
        try:
            with open(json_file_path, "r", encoding="utf-8") as f:
                existing_data = json.load(f)
        except json.JSONDecodeError:
            existing_data = []
    else:
        existing_data = []

    existing_data.append(session_results)

    with open(json_file_path, "w", encoding="utf-8") as f:
        json.dump(existing_data, f, indent=4, ensure_ascii=False)

    print("✅ Updated json.json")
    return True



def append_json_to_file(json_object, file_path):
    """
    Append a single JSON object into one JSON file as a list.
    If the file does not exist, create it with a new list.
    """
    # Load existing data if file exists, otherwise start with empty list
    if os.path.exists(file_path):
        with open(file_path, "r", encoding="utf-8") as f:
            try:
                data = json.load(f)
                if not isinstance(data, list):
                    data = []
            except json.JSONDecodeError:
                data = []
    else:
        data = []

    # Ensure json_object is a dict (if it's a JSON string, parse it)
    if isinstance(json_object, str):
        try:
            parsed = json.loads(json_object)
        except json.JSONDecodeError:
            raise ValueError("Invalid JSON string provided")
    elif isinstance(json_object, dict):
        parsed = json_object
    else:
        raise TypeError("json_object must be a dict or a JSON string")

    # Append new JSON object
    data.append(parsed)

    # Write back to file
    with open(file_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)


def _demo_session_upload_dirs(demo_session_id, upload_folder='uploads'):
    """Candidate directories for a pinned demo session upload folder."""
    if not demo_session_id:
        return []
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    dirs = [
        os.path.join(project_root, upload_folder, 'demo', str(demo_session_id)),
    ]
    try:
        from flask import current_app
        dirs.append(os.path.join(
            current_app.root_path,
            current_app.config.get('UPLOAD_FOLDER', upload_folder),
            'demo',
            str(demo_session_id),
        ))
    except RuntimeError:
        pass
    seen = set()
    unique = []
    for d in dirs:
        norm = os.path.normpath(d)
        if norm not in seen:
            seen.add(norm)
            unique.append(norm)
    return unique


def discover_trainer_guides_in_demo_session_folder(
    demo_session_id,
    uoc_path_hint=None,
    upload_folder='uploads',
) -> list:
    """Find trainer guide files in uploads/demo/{session_id}/ when stored paths are stale."""
    uoc_basename = None
    if uoc_path_hint:
        uoc_basename = os.path.basename(
            str(uoc_path_hint).replace('/', os.sep).replace('\\', os.sep)
        )
    allowed = {'.pdf', '.doc', '.docx'}
    discovered = []
    for session_dir in _demo_session_upload_dirs(demo_session_id, upload_folder):
        if not os.path.isdir(session_dir):
            continue
        for name in sorted(os.listdir(session_dir)):
            ext = os.path.splitext(name)[1].lower()
            if ext not in allowed:
                continue
            if uoc_basename and name == uoc_basename:
                continue
            discovered.append(os.path.abspath(os.path.join(session_dir, name)))
        if discovered:
            break
    return discovered


def normalize_trainer_guide_paths(paths, demo_session_id=None, uoc_path_hint=None) -> list:
    """
    Resolve trainer-guide storage paths to absolute paths that exist on disk.
    Handles semicolon-separated strings, lists, and paths relative to project root.
    """
    if not paths:
        paths = []

    if isinstance(paths, str):
        raw_parts = [p.strip() for p in paths.replace("|", ";").split(";") if p.strip()]
    elif isinstance(paths, (list, tuple)):
        raw_parts = []
        for item in paths:
            if isinstance(item, str) and ";" in item:
                raw_parts.extend(p.strip() for p in item.split(";") if p.strip())
            elif item:
                raw_parts.append(str(item).strip())
    else:
        raw_parts = [str(paths).strip()]

    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    resolved = []

    for raw in raw_parts:
        if not raw:
            continue
        candidates = [raw]
        if not os.path.isabs(raw):
            candidates.extend([
                os.path.abspath(raw),
                os.path.join(project_root, raw),
                os.path.normpath(os.path.join(project_root, raw)),
            ])
        try:
            from flask import current_app
            candidates.append(os.path.join(current_app.root_path, raw))
            upload_folder = current_app.config.get('UPLOAD_FOLDER', 'uploads')
            for root in (current_app.root_path, project_root):
                basename = os.path.basename(raw.replace('/', os.sep).replace('\\', os.sep))
                if basename:
                    candidates.extend([
                        os.path.join(root, upload_folder, 'demo', basename),
                        os.path.join(root, upload_folder, basename),
                    ])
        except RuntimeError:
            basename = os.path.basename(raw.replace('/', os.sep).replace('\\', os.sep))
            if basename:
                candidates.extend([
                    os.path.join(project_root, 'uploads', 'demo', basename),
                    os.path.join(project_root, 'uploads', basename),
                ])

        seen = set()
        unique_candidates = []
        for c in candidates:
            norm = os.path.normpath(c)
            if norm not in seen:
                seen.add(norm)
                unique_candidates.append(norm)

        found = next((c for c in unique_candidates if os.path.exists(c)), None)
        if found:
            resolved.append(os.path.abspath(found))

    if not resolved and demo_session_id:
        upload_folder = 'uploads'
        try:
            from flask import current_app
            upload_folder = current_app.config.get('UPLOAD_FOLDER', 'uploads')
        except RuntimeError:
            pass
        resolved = discover_trainer_guides_in_demo_session_folder(
            demo_session_id,
            uoc_path_hint=uoc_path_hint,
            upload_folder=upload_folder,
        )

    return resolved