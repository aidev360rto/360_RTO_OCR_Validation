
import json
from firecrawl import JsonConfig, FirecrawlApp
from pydantic import BaseModel
from typing import List
import os
import dotenv
dotenv.load_dotenv()
# Initialize Firecrawl app
firecrawl_api_key = os.getenv("FIRECRAWL_API_KEY")
app = FirecrawlApp(api_key=firecrawl_api_key)
from utils.State import InputState,OutputState
from utils.State import ExtractSchema

json_schema = {
    "type": "object",
    "properties": {
        "unit": {
            "type": "object",
            "properties": {
                "modification_history": {"type": "string"},
                "application": {"type": "string"},
                "unit_sector": {"type": "string"},
                "unit_code": {"type": "string"},
                "unit_title": {"type": "string"}
            },
            "required": ["unit_code", "unit_title"]
        },
        "elements_and_performance_criteria": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "element": {"type": "string"},
                    "performance_criteria": {
                        "type": "array",
                        "items": {"type": "string"}
                    }
                },
                "required": ["element", "performance_criteria"]
            }
        },
        "foundation_skills": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "skill": {"type": "string"},
                    "description": {"type": "string"}
                },
                "required": ["skill", "description"]
            }
        },
        "performance_evidence": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "evidence": {
                        "type": "string",
                        "description": "Main evidence point or requirement"
                    },
                    "sub_evidence": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of sub-points under this evidence (can be empty array)"
                    }
                },
                "required": ["evidence", "sub_evidence"]
            }
        },
        "knowledge_evidence": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "knowledge": {"type": "string"},
                    "sub_knowledge": {
                        "type": "array",
                        "items": {"type": "string"}
                    }
                },
                "required": ["knowledge", "sub_knowledge"]
            }
        },
        "assessment_conditions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "condition": {"type": "string"},
                    "sub_condition": {
                        "type": "array",
                        "items": {"type": "string"}
                    }
                },
                "required": ["condition", "sub_condition"]
            }
        }
    },
    "required": [
        "unit",
        "elements_and_performance_criteria",
        "foundation_skills",
        "performance_evidence",
        "knowledge_evidence",
        "assessment_conditions"
    ]
}

# JSON configuration for FireCrawl
json_config = {
    "schema": json_schema,
    "systemPrompt": """You are an expert at extracting structured training unit information from web pages.

CRITICAL INSTRUCTIONS FOR HIERARCHICAL CONTENT:

For Performance Evidence section:
1. Identify main points/Evidence (primary bullet points or numbered items)
2. Identify sub-points/Sub_Evidence (nested bullet points under main points)
3. Structure as: main point becomes 'evidence'/'major_point', nested bullets become 'sub_evidence'/'sub_point'

For Knowledge Evidence sections:
1. Identify main points/knowledge (primary bullet points or numbered items)
2. Identify sub-points/sub_knowledge (nested bullet points under main points)
3. Structure as: main point becomes 'evidence'/'major_point'/'knowledge', nested bullets become 'sub_evidence'/'sub_point'/'sub_knowledge'

For Assessment Conditions sections:
1. Identify main points/condition (primary bullet points or numbered items)
2. Identify sub-points/sub_condition (nested bullet points under main points)
3. Structure as: main point becomes 'major_point'/'condition', nested bullets become 'sub_point'/'sub_condition'

Example structure:
- Main bullet point text → evidence/major_point
  - Nested point 1 → goes in sub_evidence/sub_point array
  - Nested point 2 → goes in sub_evidence/sub_point array
- Another main point → new evidence/major_point object
  (no nested points) → sub_evidence/sub_point is empty array []

IMPORTANT: 
- If a main point has NO sub-points, set sub_evidence/sub_point to an empty array []
- DO NOT skip main points that have no sub-points
- Each main bullet is a separate object in the array
- Preserve the exact text of bullet points without modification
"""
}
# Create JSON config

# Define the function
def extract_training_unit_details(state: InputState) -> OutputState:
    print("-------------------------------------->extract uoc from code started")
    unit_code=state.get("uoc_code")
    extract_uoc_file_path=state.get("extract_uoc_file_path","TempData/uoc_extraction_result.json")
    save_to_file=True
    url = f'https://training.gov.au/Training/Details/{unit_code}/unitdetails'
    print(url)
    try:
        result = app.scrape_url(
            url,
            formats=["json"],
            json_options=json_config,
            only_main_content=False,
            timeout=120000
        )
        data = result.json
        # print("data============================>",data)
        state["extracted_uoc_json_output"] = data
        
        # Save JSON to file if requested
        if save_to_file:
            filename = f"{extract_uoc_file_path}"
            with open(filename, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        print("\033[32m-------------------------------------->extract uoc from code completed\033[0m")
        unit_data = state["extracted_uoc_json_output"]["unit"]
        validator_data = {}
        if os.path.exists("validator.json"):
            with open("validator.json", "r", encoding="utf-8") as f:
                try:
                    validator_data = json.load(f)
                except json.JSONDecodeError:
                    validator_data = {}

        validator_data["uoc_extraction"] = unit_data
        # print("validator_data============================>",validator_data)

        with open("validator.json", "w", encoding="utf-8") as f:
            json.dump(validator_data, f, indent=4, ensure_ascii=False)
        
        return state
    except Exception as e:
        error_msg = {"error": str(e)}
        return error_msg



