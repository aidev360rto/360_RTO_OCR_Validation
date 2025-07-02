import re
import json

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