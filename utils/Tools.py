import re
import json
import os
import jwt
import datetime
from dotenv import load_dotenv 
from flask import request, redirect, session, url_for, flash 
from functools import wraps
import datetime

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
		token = request.cookies.get('jwt_token')

		if not token:
			flash("You must be logged in to access this page.", "error")
			return redirect(url_for('login'))

		try:
			payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=["HS256"])
			email = payload.get('sub')
			if not email:
				raise jwt.InvalidTokenError("Missing subject in token")
		except jwt.ExpiredSignatureError:
			flash("Session expired. Please login again.", "error")
			return redirect(url_for('login'))
		except jwt.InvalidTokenError:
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