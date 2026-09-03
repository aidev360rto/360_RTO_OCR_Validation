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


def _normalize_status(raw: object) -> str:
    """Map any agent's status wording (e.g. 'Fully maps', 'Fully mapped',
    'Does Not map', "Doesn't Map") to the canonical traffic_light_totals keys.
    """
    s = str(raw or "").strip().lower()
    if "not applicable" in s or s in ("n/a", "na"):
        return "not_applicable"
    if "fully" in s:
        return "fully_maps"
    if "partial" in s:
        return "partially_maps"
    if "not map" in s or "does not" in s or "doesn't" in s or "does_not" in s:
        return "does_not_map"
    return ""


def _count_artefact_statuses(entry: dict, totals: dict) -> None:
    """Tally the assessment_instructions/marking_guide/assessment_instrument
    status of a single PC/PE/KE/AC entry into totals."""
    for block_key in ("assessment_instructions", "marking_guide", "assessment_instrument"):
        block = entry.get(block_key) if isinstance(entry, dict) else None
        if not isinstance(block, dict):
            continue
        status = _normalize_status(block.get("status") or block.get("mapping_status"))
        if status:
            totals[status] += 1


def _count_hierarchical_statuses(nodes: list, totals: dict) -> None:
    """Recursively tally status for KE/AC nodes, which nest via 'children'."""
    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        _count_artefact_statuses(node, totals)
        _count_hierarchical_statuses(node.get("children"), totals)


def compute_traffic_light_totals(combined_json: dict) -> dict:
    """
    Deterministically recompute traffic_light_totals from the raw agent
    outputs in combined.json, instead of relying on the LLM to count them.
    This guarantees the totals are internally consistent with the per-item
    statuses shown elsewhere in the report.
    """
    totals = {"fully_maps": 0, "partially_maps": 0, "does_not_map": 0, "not_applicable": 0}

    # Performance Criteria (eapc_agent): element.performance_criteria[*]
    for element in combined_json.get("validation_mapping") or []:
        for pc in (element or {}).get("performance_criteria") or []:
            _count_artefact_statuses(pc, totals)

    # Foundation Skills (fs_agent): single mapping_status per skill
    for skill in combined_json.get("foundation_skills_mapping") or []:
        status = _normalize_status((skill or {}).get("mapping_status"))
        if status:
            totals[status] += 1

    # Performance Evidence (pe_agent): item + nested sub_evidence_validations
    for item in combined_json.get("performance_evidence_validation") or []:
        if not isinstance(item, dict):
            continue
        _count_artefact_statuses(item, totals)
        for sub in item.get("sub_evidence_validations") or []:
            _count_artefact_statuses(sub, totals)

    # Knowledge Evidence (ke_agent): hierarchical nodes via 'children'
    _count_hierarchical_statuses(combined_json.get("knowledge_evidence_validation"), totals)

    # Assessment Conditions (ac_agent): hierarchical nodes via 'children'
    _count_hierarchical_statuses(combined_json.get("assessment_conditions_validation"), totals)

    return totals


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

Each finding/skill bullet's "detail" text MUST start with the specific requirement identifiers it covers, exactly as they appear in combined.json, so a reader can trace the bullet back to the detailed mapping tables — for example "PC 1.1-1.4, 2.1-2.3: ..." (validation_mapping element/PC codes), "KE 1.1, 1.3, 2.2: ..." (knowledge_evidence_validation numbers), "PE 1.7, 3.4: ..." (performance_evidence_validation evidence codes), or "AC 3, 6: ..." (assessment_conditions_validation numbers). Do not summarise a whole category in a single bullet with no identifiers — if a status pattern is genuinely shared by many requirements, list all their identifiers, not just a general description.

Each PC/PE/KE/AC entry in combined.json already carries a mapping status (fully_maps/partially_maps/does_not_map) assigned by the specialist agent that validated it. Do NOT re-judge or override that status — summarise it faithfully:
• assessment_instructions → restate the status already assigned in combined.json, with a brief note citing the tool/section names.
• marking_guide → restate the status already assigned in combined.json for the marking guide.
• assessment_instrument → restate the status already assigned in combined.json for the instrument.

Provide clear, actionable rectification_recommendations (add/remove/update specific items; reference exact workbook/template/question numbers when available).

traffic_light_totals will be recalculated automatically from the raw data after this response, so your figures there are a best-effort estimate only — do not spend effort making them precise.

Do NOT invent content, and do NOT assign a status that contradicts the one already present in combined.json for that item.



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

        # Override the LLM's self-reported totals with a deterministic count
        # from the raw agent outputs, so the report's Overview numbers can
        # never contradict the per-item statuses shown in the detailed
        # mapping sections. Falls back silently to the LLM's totals (or
        # leaves the field absent) if combined_json isn't in the expected
        # shape, so this never breaks report generation.
        if isinstance(output, dict):
            try:
                output["traffic_light_totals"] = compute_traffic_light_totals(combined_json)
            except Exception as e:
                print(f"\033[33mCV: falling back to LLM-reported traffic_light_totals: {e}\033[0m")

        # Save output
        os.makedirs(os.path.dirname(output_file_path), exist_ok=True)
        with open(output_file_path, "w", encoding="utf-8") as f:
            json.dump(output, f, indent=4, ensure_ascii=False)

        # Update graph state contract
        return {"cv_agent_output": output}

    except Exception as e:
        return {"error": f"OpenAI response error: {str(e)}"}
