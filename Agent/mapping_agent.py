import os
import json
from openai import OpenAI
from utils.State import OutputState
from dotenv import load_dotenv
from typing import List, Optional
from pydantic import BaseModel

load_dotenv()

# ---------------- Schema ----------------
class MappingRow(BaseModel):
    performance_criteria_id:List[float] = []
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


        # Load combined.json (merged agent outputs)
    try:
        with open("combined.json", "r", encoding="utf-8") as f:
            combined_data = json.load(f)
    except Exception as e:
        print(f"\033[31mError loading combined.json: {str(e)}\033[0m")
        return None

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
    assessment_conditions_validation = merged_data.get("assessment_conditions_validation", [])
    foundation_skills_mapping = merged_data.get("foundation_skills_mapping", [])
    performance_evidence_validation = merged_data.get("performance_evidence_validation", [])
    knowledge_evidence_validation = merged_data.get("knowledge_evidence_validation", [])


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
        system_prompt = """
You are an Assessment Validation Assistant.

Your task is to generate a complete **mapping report** in a structured JSON format that mirrors the table structure used in assessment validation.

### Instructions:
1. Each roofw  the report must represent one **Performance Criteria (PC)**.
2. Use the **Performance Criteria ID** from `validation_mapping` as the main row key.
3. For each PC, map and integrate:
   - **Knowledge Evidence (KE)** from `knowledge_evidence_validation`
   - **Performance Evidence (PE)** from `performance_evidence_validation`
   - **Assessment Conditions (AC)** from `assessment_conditions_validation`
   - **Foundation Skills (FS)** from `foundation_skills_mapping`
   - **Assessment Questions/Tasks** from `validation_mapping` (split into Practical Demonstration tasks and Written Knowledge tasks)
4. Ensure that **all evidence types are aligned** correctly with the Performance Criteria ID.
5. If multiple evidences apply, include them as lists.
6. If no mapping is available for a category, return an empty list `[]`.:

in the written_knowledge and  practical_demonstration is like "TASK A2 Q1" do not include longer descriptions or explanations, just the task codes.
     


# Example data from your table (row 1.1)
example_mapping = ValidationMapping(
    performance_criteria_id="1.1",
    performance_criteria="1.1.1",
    knowledge_evidence=["1 KE1"],
    performance_evidence=["1 PE1", "1 PE3"],
    assessment_conditions=[],
    foundational_skills=[],
    practical_demonstration=[
        "TASK A2 Q1",
        "TASK A2 Q16",
        "TASK A2 Q18",
        "TASK A2 Q3",
        "TASK A2 Q4",
        "TASK A2 Q5",
        "TASK A2 QIMAGE SET B"
    ],
    written_knowledge=[
        "TASK A1A Q1",
        "TASK A1A Q14",
        "TASK A1A Q3"
    ]
)


### Output Rules:
- Do not add commentary, explanations, or extra text.
- Ensure every Performance Criteria ID is included in the table.
- The JSON must be valid and directly usable by a parser.

"""

        # User Prompt
        user_prompt = f"""
Unit of Competency (UoC) and Trainer Guide details:
elements_and_performance_criteria: {validation_mapping}
foundation_skills: {foundation_skills_mapping}
assessment_conditions: {assessment_conditions_validation}
performance_evidence: {performance_evidence_validation}
knowledge_evidence: {knowledge_evidence_validation}
"""

        print("\033[33m-------------------------------------->Mapping Agent processing...\033[0m")

        response = client.responses.parse(
            model="gpt-4.1",
            input=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            text_format=MappingTable,  # Pydantic schema
        )

        output_json = response.output_text

        # Validate JSON against schema
        try:
            validated = MappingTable.parse_raw(output_json)
        except Exception as ve:
            print(f"\033[31mSchema validation failed: {ve}\033[0m")
            return None

        # Save output
        state["mapping_agent_output"] = validated.dict()

        print("\033[34m-------------------------------------->Mapping Agent completed\033[0m")

        extract_file_path = "TempData/mapping_agent.json"
        with open(extract_file_path, "w", encoding="utf-8") as f:
            json.dump(validated.dict(), f, indent=2)

        return {"mapping_agent_output": validated.dict()}

    except Exception as e:
        print(f"\033[31mError during run: {str(e)}\033[0m")
        return None
