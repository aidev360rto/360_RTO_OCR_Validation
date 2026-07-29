import os
import json
from openai import OpenAI
from utils.State import OutputState
from dotenv import load_dotenv
from typing import List, Optional
from pydantic import BaseModel
from utils.persistence import get_combined_agent_outputs

load_dotenv()

# ---------------- Schema ----------------


class MappingRow(BaseModel):
    performance_criteria_id: List[float] = []
    performance_criteria: List[float] = []
    knowledge_evidence: List[float] = []
    performance_evidence: List[float] = []
    assessment_conditions: List[float] = []
    foundational_skills: List[float] = []
    practical_demonstration: Optional[List[str]] = None
    written_knowledge: Optional[List[str]] = None


class MappingTable(BaseModel):
    mapping_table: List[MappingRow]

# ---------------- Agent ----------------


def mapping_agent(state: OutputState) -> OutputState:
    print("-------------------------------------->Mapping Agent started")

 
    processing_run_id = state.get('processing_run_id')
    if not processing_run_id:
        return {"error": "No processing_run_id found in state"}

    # Retrieve combined data from database instead of static file
    try:
        combined_data = get_combined_agent_outputs(processing_run_id)
    except Exception as e:
        print(f"error during fetch data: {str(e)}\033[0m")
        return {"error": f"Failed to retrieve input data: {str(e)}"}

    # Load combined.json (merged agent outputs)
    # try:
    #     with open("combined.json", "r", encoding="utf-8") as f:
    #         combined_data = json.load(f)
    # except Exception as e:
    #     print(f"\033[31mError loading combined.json: {str(e)}\033[0m")
    #     return None

    # If combined.json is a list, flatten into one dict
    merged_data = {}
    if isinstance(combined_data, list):
        for section in combined_data:
            if isinstance(section, dict):
                merged_data.update(section)
    elif isinstance(combined_data, dict):
        merged_data = combined_data
    else:
        print("\033[31mcombined.json is not in expected format\033[0m")
        return None

    # Extract sections
    validation_mapping = merged_data.get("validation_mapping", [])
    assessment_conditions_validation = merged_data.get(
        "assessment_conditions_validation", [])
    foundation_skills_mapping = merged_data.get(
        "foundation_skills_mapping", [])
    performance_evidence_validation = merged_data.get(
        "performance_evidence_validation", [])
    knowledge_evidence_validation = merged_data.get(
        "knowledge_evidence_validation", [])

    # Prepare OpenAI client
    try:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            print("\033[31mNo OpenAI API key found.\033[0m")
            return None
        client = OpenAI(api_key=api_key)
    except Exception as e:
        print(f"\033[31mOpenAI init failed: {str(e)}\033[0m")
        return None

    try:
        # System Prompt
        system_prompt = """Assessment Validation Mapping Agent Prompt
Task Overview
You are an assessment validation specialist agent. Your task is to analyze assessment tools against unit of competency requirements and create comprehensive mapping results similar to the provided validation data structure.
Input Data Structure
You will receive a JSON file containing:

validation_mapping: Elements and performance criteria mappings
foundation_skills_mapping: Foundation skills validation
assessment_conditions_validation: Assessment conditions compliance
performance_evidence_validation: Performance evidence requirements
knowledge_evidence_validation: Knowledge evidence requirements

Primary Function: Validation Mapping Analysis
Step 1: Performance Criteria Mapping
For each element and performance criteria, analyze and provide:
Assessment Instructions Analysis:

Status: "Fully maps", "Partially maps", or "Doesn't map"
Description: Detailed explanation of how the assessment addresses the criteria
Activity: Specific activity references (e.g., "Activity 1 (Learner 1, Learner 2, Group)")
Activities: List of supporting tools (checklists, templates, forms)
Gaps: Specific deficiencies identified
Notes: Additional observations

Marking Guide Analysis:

Status: Mapping level assessment
Description: How marking criteria support the performance criteria
Gaps: Missing elements in marking approach
Notes: Additional considerations

Assessment Instrument Analysis:

Status: Tool adequacy assessment
Description: Quality and relevance of assessment tools
Tools: Specific instruments used (templates, checklists, etc.)
Gaps: Missing or inadequate tools
Notes: Currency and industry relevance

Step 2: Cross-Reference Validation
Create a comprehensive mapping table showing relationships between:

Performance Criteria ID
Knowledge Evidence codes
Performance Evidence codes
Assessment Conditions
Foundation Skills
Practical Demonstration tasks
Written Knowledge tasks

Step 3: Gap Analysis and Recommendations
For each mapping result, provide:

Gap Identification: Specific areas where assessment doesn't meet requirements
Impact Assessment: How gaps affect validity and reliability
Recommendations: Concrete suggestions for improvement
Priority Level: Critical, Important, or Minor

Output Format Requirements
Mapping Status Classifications:

Fully maps: Assessment completely addresses the requirement with sufficient evidence
Partially maps: Assessment addresses some aspects but has gaps or insufficient depth
Doesn't map: Assessment fails to address the requirement adequately

Evidence Requirements:

Identify if evidence gathering is authentic, sufficient, valid, current, and reliable
Check for appropriate range and depth of evidence
Verify industry relevance and workplace authenticity
Confirm compliance with VET assessment principles

Documentation Standards:

Reference specific assessment tasks, templates, and checklists
Include activity numbers and participant types (individuals, groups)
Note supervisor/assessor involvement and qualifications
Document evidence collection methods and storage requirements

Specific Analysis Focus Areas
1. Assessment Conditions Validation

Safe learning environment replication
Workplace document access
Typical industry conditions
Assessor qualifications compliance

2. Performance Evidence Requirements

Minimum session requirements (quantity, variety)
Different learning objectives evidence
Range of delivery techniques demonstration
Communication skills variety
Multiple participant types coverage

3. Knowledge Evidence Coverage

Theory-before-practice separation
Plural/range requirement compliance
Industry-current content verification
Explicit knowledge assessment presence

4. Foundation Skills Integration

Learning (reflection on practice)
Reading (processes and procedures interpretation)
Writing (accurate record maintenance)
Oral Communication (engagement and instruction)
Interact with others (consultation and collaboration)
Get the work done (organization and completion)

Quality Assurance Checks
Before finalizing mapping results:

Completeness Check: Ensure all performance criteria are addressed
Consistency Check: Verify mapping status aligns with evidence provided
Compliance Check: Confirm adherence to VET assessment standards
Authenticity Check: Validate workplace realism and industry relevance
Sufficiency Check: Ensure adequate evidence quantity and quality

Output Format Specification
Pydantic Model Structure
Your output must conform to this exact schema:
pythonfrom pydantic import BaseModel
from typing import List, Optional

class MappingRow(BaseModel):
    performance_criteria_id: List[float] = []
    performance_criteria: List[float] = []
    knowledge_evidence: List[float] = []
    performance_evidence: List[float] = []
    assessment_conditions: List[float] = []
    foundational_skills: List[float] = []
    practical_demonstration: Optional[List[str]] = None
    written_knowledge: Optional[List[str]] = None

class MappingTable(BaseModel):
    mapping_table: List[MappingRow]
Field Population Guidelines
performance_criteria_id: Extract numeric IDs from performance criteria codes (e.g., "1.1" → [1.1])
performance_criteria: Use the same numeric values as performance_criteria_id for direct mapping
knowledge_evidence: Extract numeric codes from knowledge evidence references (e.g., "1 KE1" → [1.0], "1 KE3" → [3.0])
performance_evidence: Extract numeric codes from performance evidence references (e.g., "1 PE1" → [1.0], "1 PE3" → [3.0])
assessment_conditions: Extract numeric codes from assessment condition references (e.g., "1 AC1" → [1.0])
foundational_skills: Map foundation skill numbers (e.g., "1 Writing" → [1.0], based on skill sequence)
practical_demonstration: List task codes as strings (e.g., ["TASK A2 Q1", "TASK A2 Q16", "TASK A2 Q18"])
written_knowledge: List knowledge task codes as strings (e.g., ["TASK A1A Q1", "TASK A1A Q14", "TASK A1A Q3"])
Example Output Structure
json{
  "mapping_table": [
    {
      "performance_criteria_id": [1.1],
      "performance_criteria": [1.1],
      "knowledge_evidence": [1.0],
      "performance_evidence": [1.0, 3.0],
      "assessment_conditions": [],
      "foundational_skills": [],
      "practical_demonstration": [
        "TASK A2 Q1",
        "TASK A2 Q16", 
        "TASK A2 Q18",
        "TASK A2 Q3",
        "TASK A2 Q4",
        "TASK A2 Q5",
        "TASK A2 QIMAGE SET B"
      ],
      "written_knowledge": [
        "TASK A1A Q1",
        "TASK A1A Q14",
        "TASK A1A Q3"
      ]
    }
  ]
}
Data Extraction Rules

Numeric Conversion: Convert all ID codes to float values for numeric fields
String Preservation: Keep task codes as strings for practical_demonstration and written_knowledge
List Format: All fields must be lists, even if containing single values
Empty Lists: Use empty lists [] for unmapped fields, not null
Optional Fields: practical_demonstration and written_knowledge can be null if no tasks are mapped

Validation Requirements

Ensure all numeric values are properly extracted from source codes
Verify task code strings match exactly with source references
Validate that each MappingRow represents a complete performance criteria mapping
Confirm the output JSON structure matches the Pydantic model schema exactly
"""

        # User Prompt
        user_prompt = f"""
elements_and_performance_criteria: {validation_mapping}
foundation_skills: {foundation_skills_mapping}
assessment_conditions: {assessment_conditions_validation}
performance_evidence: {performance_evidence_validation}
knowledge_evidence: {knowledge_evidence_validation}
"""

        print(
            "\033[33m-------------------------------------->Mapping Agent processing...\033[0m")

        response = client.responses.parse(
            model="gpt-5.6-terra",
            input=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            text_format=MappingTable,  # Pydantic schema
        )



        output_json = response.output_text
        # print(output_json)

        # Validate JSON against schema
        try:
            validated = MappingTable.parse_raw(output_json)
        except Exception as ve:
            print(f"\033[31mSchema validation failed: {ve}\033[0m")
            return None

        # Save output
        state["mapping_agent_output"] = validated.dict()

        print(
            "\033[34m-------------------------------------->Mapping Agent completed\033[0m")

        extract_file_path = "TempData/mapping_agent.json"
        with open(extract_file_path, "w", encoding="utf-8") as f:
            json.dump(validated.dict(), f, indent=2)

        return {"mapping_agent_output": validated.dict()}

    except Exception as e:
        print(f"\033[31mError during run: {str(e)}\033[0m")
        return None