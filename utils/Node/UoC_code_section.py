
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
from pydantic import BaseModel
from typing import List

# 🔹 Basic Unit Metadata
class UnitInfo(BaseModel):
    modification_history: str
    application: str
    unit_sector: str

# 🔹 Elements and Performance Criteria
class ElementAndCriteria(BaseModel):
    element: str
    performance_criteria: List[str]

# 🔹 Foundation Skills
class FoundationSkill(BaseModel):
    skill: str
    description: str

# 🔹 Performance Evidence
class PerformanceEvidence(BaseModel):
    evidence_requirements: List[str]

# 🔹 Assessment Conditions
class AssessmentConditions(BaseModel):
    description: str

# 🔹 Superseded Mapping
class KnowledgeEvidence(BaseModel):
    knowledge_evidence: List[str]

# 🔹 Unified Final Schema
class ExtractSchema(BaseModel):
    unit: UnitInfo
    elements_and_performance_criteria: List[ElementAndCriteria]
    foundation_skills: List[FoundationSkill]
    performance_evidence: PerformanceEvidence
    knowledge_evidence: KnowledgeEvidence
    assessment_conditions: AssessmentConditions


# Create JSON config
json_config = JsonConfig(schema=ExtractSchema)

# Define the function
def extract_training_unit_details(state: InputState) -> OutputState:
    print("-------------------------------------->extract uoc fro code started")
    unit_code=state.get("uoc_code")
    extract_uoc_file_path=state.get("extract_uoc_file_path","TempData/uoc_extraction_result.json")
    save_to_file=True
    url = f'https://training.gov.au/Training/Details/{unit_code}/unitdetails'
    try:
        result = app.scrape_url(
            url,
            formats=["json"],
            json_options=json_config,
            only_main_content=False,
            timeout=120000
        )
        data = result.json
        state["extracted_uoc_json_output"] = data
        
        # Save JSON to file if requested
        if save_to_file:
            filename = f"{extract_uoc_file_path}"
            with open(filename, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        print("-------------------------------------->extract uoc fro code completed")
        
        return state
    except Exception as e:
        error_msg = {"error": str(e)}
        return error_msg



