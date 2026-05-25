import os
import json
from openai import OpenAI
from dotenv import load_dotenv
from utils.cv_state import AssessmentValidationReport
from utils.persistence import get_combined_agent_outputs

load_dotenv()


def load_combined_json(source: object, default_path: str = "combined.json"):
    """
    Load the merged agent outputs that should be sent to OpenAI.

    Priority:
    1) Explicit dict passed in.
    2) Explicit path passed in (str).
    3) Fallback to the on-disk combined.json produced by previous agents.
    """
    if isinstance(source, dict):
        return source

    if isinstance(source, str):
        with open(source, "r", encoding="utf-8") as f:
            return json.load(f)

    # Fallback: always try the canonical combined.json file
    with open(default_path, "r", encoding="utf-8") as f:
        return json.load(f)


def cv_agent(state, output_file_path: str = "TempData/compliance_validator_output.json"):
    print("--------------------------------------> Compliance Validator Agent started")

    processing_run_id = state.get('processing_run_id')
    if not processing_run_id:
        return {"error": "No processing_run_id found in state"}

    # Retrieve combined data from database instead of static file
    try:
        combined_json = get_combined_agent_outputs(processing_run_id)
        print("\033[34mInput JSON loaded successfully\033[0m")
    except Exception as e:
        print(f"\033[31mError loading input JSON: {str(e)}\033[0m")
        return {"error": f"Failed to load input: {str(e)}"}

    # Initialize OpenAI client
    try:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            return {"error": "No API key found"}
        client = OpenAI(api_key=api_key)
    except Exception as e:
        return {"error": f"Failed to init OpenAI client: {str(e)}"}

    # Compliance report schema (used for instructions only)
    schema = {
  "traffic_light_legend": {
    "fully_maps": {"label":"Fully Maps","color_hex":"#4CAF50"},
    "partially_maps": {"label":"Partially Maps","color_hex":"#FFC107"},
    "does_not_map": {"label":"Does not map","color_hex":"#F44336"}
    },
  "notes": "string",
  "overall_comments": {
    "heading": "Overall Comments",
    "major_risks_intro": "Major risks to non-compliance identified are as follows:",
    "bullets": [
      {"text": "string", "status": "fully_maps|partially_maps|does_not_map"}
    ]
    },
  "traffic_light_totals": {
    "fully_maps": 0,
    "partially_maps": 0,
    "does_not_map": 0,
    "not_applicable": 0
    }
}
    try:
        # Build prompt
        prompt = f"""
You are a VET Compliance Validator that outputs ONLY JSON matching the provided schema. Do not include markdown or explanations.

User Instruction:
You are given a merged analysis file (combined.json) containing the unit metadata and validation artefacts (PC, KE, PE, AC, tools, mapping notes).
Read it carefully and produce a Traffic-Light Compliance Validator Report in the EXACT JSON structure below.
Return a SINGLE JSON object, UTF-8, no extra text.

Instructions:

Build overall_comments and overall_findings bullets from recurring issues and risks in combined.json (e.g., missing marking guides, unclear instructions, redundant templates). Tag each bullet with the appropriate status.

For each column:
• assessment_instructions → judge whether instructions fully enable demonstration (fully_maps), partially enable (partially_maps), or are missing/misaligned (does_not_map). Put brief notes citing the tool/section names from combined.json.
• marking_guide → decide presence and adequacy of marking guides/decision rules/model answers.
• assessment_instrument → decide whether there is an instrument to capture performance, assessor feedback, and outcome.

Provide clear, actionable rectification_recommendations (add/remove/update specific items; reference exact workbook/template/question numbers when available).

Count statuses across all PCs and fill traffic_light_totals.

If evidence is not present in combined.json, choose does_not_map and explain in notes. Do NOT invent content.



Rules:
- Output only valid JSON in the above structure.
- Do not include explanations or text outside the JSON.

Input JSON:
{json.dumps(combined_json, indent=2)}
"""

        response = client.responses.parse(
            model="gpt-4.1",
            input=prompt,
            temperature=0,
            text_format=AssessmentValidationReport
        )

        output_text = response.output_text.strip()

        try:
            output = json.loads(output_text)
        except json.JSONDecodeError:
            output = {"raw_output": output_text}

        # Save output
        os.makedirs(os.path.dirname(output_file_path), exist_ok=True)
        with open(output_file_path, "w", encoding="utf-8") as f:
            json.dump(output, f, indent=4, ensure_ascii=False)

        # Update graph state contract
        return {"cv_agent_output": output}

    except Exception as e:
        return {"error": f"OpenAI response error: {str(e)}"}
