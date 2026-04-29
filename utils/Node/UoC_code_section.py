import json
import logging
from firecrawl import Firecrawl
from typing import Dict, Any
import os
import re
import dotenv
import time

dotenv.load_dotenv()

logger = logging.getLogger(__name__)

# Initialize Firecrawl app
firecrawl_api_key = os.getenv("FIRECRAWL_API_KEY")
app = Firecrawl(api_key=firecrawl_api_key)

from utils.State import InputState, OutputState
from utils.State import ExtractSchema  # if you use it elsewhere


# =====================================
# MARKER PROMPT + FLAT SCHEMA
# =====================================

MARKER_PROMPT = """
Extract training unit information as a FLAT list with nesting markers.

CRITICAL INSTRUCTIONS FOR EVIDENCE SECTIONS:
For Performance Evidence, Knowledge Evidence, and Assessment Conditions:
1. Extract each line as a SEPARATE string in the array
2. Use markers to show hierarchy:
   - Level 1 (main point): "MAIN: text here"
   - Level 2 (sub-point): "SUB: text here"
   - Level 3 (sub-sub-point): "SUBSUB: text here"

EXAMPLE for Performance Evidence:
[
  "MAIN: while performing the above treatment or services follow organisational procedures for safe:",
  "SUB: cleaning of blood or body fluid spills",
  "SUB: disposal of sharps and single use instruments",
  "SUB: select, prepare, use and store cleaning and disinfection equipment and products for:",
  "SUBSUB: equipment",
  "SUBSUB: general salon areas",
  "SUBSUB: work surfaces",
  "SUB: sequencing cleaning and disinfection procedures for effective decontamination",
  "SUB: identifying workplace hazards and following organisational procedures for reporting:",
  "SUBSUB: chemical spills",
  "SUBSUB: broken or faulty tools and equipment",
  "SUBSUB: fire"
]

EXAMPLE for Knowledge Evidence:
(same style as above)

EXAMPLE for Assessment Conditions:
(same style as above)

IMPORTANT:
- Skip intro text like "Evidence of the ability to complete..."
- Preserve exact nesting from HTML <ul><li> structure
- Every bullet point = one array item with appropriate marker
- DO NOT skip any nested items

Extract all content with hierarchy markers.
"""

flat_schema = {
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
            "items": {"type": "string"}
        },
        "knowledge_evidence": {
            "type": "array",
            "items": {"type": "string"}
        },
        "assessment_conditions": {
            "type": "array",
            "items": {"type": "string"}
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


# =====================================
# MARKER → NESTED PARSING
# =====================================

def parse_marked_list_generic(
    marked_list,
    main_key: str,
    sub_key: str,
    subsub_key: str
):
    """
    Convert a flat list of marker strings (MAIN/SUB/SUBSUB)
    into a nested structure with 2–3 levels.

    Example input:
    [
      "MAIN: main text",
      "SUB: sub item 1",
      "SUB: sub item 2:",
      "SUBSUB: sub-sub 1",
      "SUBSUB: sub-sub 2"
    ]
    """
    result = []
    current_main = None
    current_sub_obj = None  # for SUB items that own SUBSUBs

    if not marked_list:
        return result

    for raw in marked_list:
        if raw is None:
            continue

        text = str(raw).strip()
        if not text:
            continue

        if text.startswith("MAIN:"):
            # Flush previous main
            if current_main:
                if current_sub_obj:
                    current_main[sub_key].append(current_sub_obj)
                    current_sub_obj = None
                result.append(current_main)

            current_main = {
                main_key: text[len("MAIN:"):].strip(),
                sub_key: []
            }
            current_sub_obj = None

        elif text.startswith("SUB:"):
            if current_main is None:
                # If SUB appears before MAIN, treat it as MAIN fallback
                current_main = {
                    main_key: text[len("SUB:"):].strip(),
                    sub_key: []
                }
                continue

            content = text[len("SUB:"):].strip()

            # If we were building a sub_obj, flush it
            if current_sub_obj:
                current_main[sub_key].append(current_sub_obj)
                current_sub_obj = None

            # If it ends with ":", assume it owns sub-sub bullets
            if content.endswith(":"):
                current_sub_obj = {
                    "sub_point": content,
                    subsub_key: []
                }
            else:
                # Simple sub bullet string
                current_main[sub_key].append(content)

        elif text.startswith("SUBSUB:"):
            content = text[len("SUBSUB:"):].strip()
            if current_main is None:
                # No main at all, just ignore or create dummy
                continue

            if current_sub_obj:
                # Attach as sub-sub bullet
                current_sub_obj[subsub_key].append(content)
            else:
                # If no current SUB object, attach as simple sub item
                current_main[sub_key].append(content)

        else:
            # Non-marked line – attach to current main as simple sub item
            if current_main is not None:
                current_main[sub_key].append(text)

    # Flush last main
    if current_main:
        if current_sub_obj:
            current_main[sub_key].append(current_sub_obj)
        result.append(current_main)

    return result


def transform_flat_to_nested(flat_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Take Firecrawl flat output (with markers) and build
    the full nested structure for all evidence sections.
    """
    nested = json.loads(json.dumps(flat_data))  # deep copy

    # Performance Evidence
    if "performance_evidence" in nested and isinstance(nested["performance_evidence"], list):
        nested["performance_evidence"] = parse_marked_list_generic(
            nested["performance_evidence"],
            main_key="evidence",
            sub_key="sub_evidence",
            subsub_key="sub_sub_evidence"
        )

    # Knowledge Evidence
    if "knowledge_evidence" in nested and isinstance(nested["knowledge_evidence"], list):
        nested["knowledge_evidence"] = parse_marked_list_generic(
            nested["knowledge_evidence"],
            main_key="knowledge",
            sub_key="sub_knowledge",
            subsub_key="sub_sub_knowledge"
        )

    # Assessment Conditions
    if "assessment_conditions" in nested and isinstance(nested["assessment_conditions"], list):
        nested["assessment_conditions"] = parse_marked_list_generic(
            nested["assessment_conditions"],
            main_key="condition",
            sub_key="sub_condition",
            subsub_key="sub_sub_condition"
        )

    return nested


# =====================================
# SIMPLE MARKDOWN PARSER (FALLBACK)
# =====================================

def parse_markdown_to_structure(markdown: str) -> dict:
    """
    Very basic markdown parsing fallback.
    Only tries to get unit_code and unit_title.
    """
    logger.info("   Parsing markdown fallback...")
    
    data = {
        "unit": {},
        "elements_and_performance_criteria": [],
        "foundation_skills": [],
        "performance_evidence": [],
        "knowledge_evidence": [],
        "assessment_conditions": []
    }
    
    lines = markdown.split("\n")

    # Try to extract unit_code
    for line in lines:
        lower = line.lower()
        if "unit code" in lower:
            match = re.search(r'([A-Z]{3,}[A-Z0-9]+)', line)
            if match:
                data["unit"]["unit_code"] = match.group(1)

    # Try to extract first decent title line
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if len(stripped) > 5:
            # Simple heuristic
            data["unit"].setdefault("unit_title", stripped)
            break

    logger.warning("   Markdown fallback only extracts basic unit info.")
    return data


# =====================================
# VALIDATION / SUMMARY (LIGHT)
# =====================================

def basic_validate(data: dict):
    """
    Light sanity check – logs only, doesn't mutate.
    """
    logger.info("Basic validation:")
    for section in ["performance_evidence", "knowledge_evidence", "assessment_conditions"]:
        items = data.get(section, [])
        logger.info("   %s: %d top-level items", section, len(items))
        if items and isinstance(items[0], dict):
            sub_key = (
                "sub_evidence" if section == "performance_evidence"
                else "sub_knowledge" if section == "knowledge_evidence"
                else "sub_condition"
            )
            nested_count = 0
            triple_nested_count = 0
            for it in items:
                subs = it.get(sub_key, [])
                for s in subs:
                    if isinstance(s, dict):
                        nested_count += 1
                        if any(isinstance(x, str) for x in s.values()) and any(
                            isinstance(v, list) for k, v in s.items() if k.startswith("sub_sub_")
                        ):
                            triple_nested_count += 1
            logger.info("      nested level-2 objects: %d, with sub-sub: %d", nested_count, triple_nested_count)


# =====================================
# EXTRACTION WITH RETRY + FALLBACK
# =====================================

def extract_with_retry(url: str, max_retries: int = 3) -> dict:
    """
    Extract with retry logic.
    1) Try flat marker schema (main strategy).
    2) Fallback: markdown.
    3) Fallback: minimal unit extract.
    """
    # ---------- Strategy 1: Flat marker extraction ----------
    logger.info("Strategy 1: Flat marker extraction...")

    for attempt in range(max_retries):
        try:
            result = app.scrape(
                url=url,
                formats=[{
                    "type": "json",
                    "schema": flat_schema,
                    "prompt": MARKER_PROMPT
                }],
                # timeout=180000  # ms
                timeout=30000,
                wait_for=15000,
                skip_tls_verification=True,
                max_age=0,
            )

            logger.info("Flat extraction success on attempt %d", attempt + 1)

            flat_data = result.json if hasattr(result, "json") else result
            nested_data = transform_flat_to_nested(flat_data)

            return nested_data

        except Exception as e:
            error_str = str(e)
            logger.warning("Attempt %d failed: %s", attempt + 1, error_str[:150])

            if "timeout" in error_str.lower() and attempt < max_retries - 1:
                wait = (attempt + 1) * 5
                logger.info("Retrying in %ds...", wait)
                time.sleep(wait)
            else:
                break

    # ---------- Strategy 2: Markdown fallback ----------
    logger.info("Strategy 2: Markdown extraction (fallback)...")

    try:
        result = app.scrape(
            url=url,
            formats=["markdown"],
            timeout=60000
        )

        md = getattr(result, "markdown", None) or result.get("markdown", "")
        if md:
            logger.info("Got markdown (%d chars)", len(md))
            parsed_data = parse_markdown_to_structure(md)
            return parsed_data

    except Exception as e:
        logger.error("Markdown fallback failed: %s", str(e)[:150])

    # ---------- Strategy 3: Minimal extraction ----------
    logger.info("Strategy 3: Minimal extraction (unit only)...")

    try:
        simple_schema = {
            "type": "object",
            "properties": {
                "unit": {
                    "type": "object",
                    "properties": {
                        "unit_code": {"type": "string"},
                        "unit_title": {"type": "string"}
                    }
                }
            }
        }

        result = app.scrape(
            url=url,
            formats=[{
                "type": "json",
                "schema": simple_schema,
                "prompt": "Extract unit code and unit title only."
            }],
            timeout=30000
        )

        data = result.json if hasattr(result, "json") else result

        # Fill required fields with empty arrays
        data.setdefault("elements_and_performance_criteria", [])
        data.setdefault("foundation_skills", [])
        data.setdefault("performance_evidence", [])
        data.setdefault("knowledge_evidence", [])
        data.setdefault("assessment_conditions", [])

        logger.warning("Partial extraction only (unit info).")
        return data

    except Exception as e:
        logger.error("Minimal extraction failed: %s", str(e)[:150])

    raise Exception("All extraction strategies failed")


# =====================================
# MAIN ENTRYPOINT
# =====================================

def extract_training_unit_details(state: InputState) -> OutputState:
    """
    Main function used in your graph/agent.
    Uses Firecrawl + marker prompt, transforms to nested JSON,
    validates, saves to file and updates validator.json.
    """
    logger.info("extract uoc from code started")

    unit_code = state.get("uoc_code")
    extract_uoc_file_path = state.get("extract_uoc_file_path", "TempData/uoc_extraction_result.json")
    save_to_file = True

    url = f"https://training.gov.au/Training/Details/{unit_code}/unitdetails"
    logger.info("URL: %s", url)
    logger.info("Unit Code: %s", unit_code)

    try:
        # STEP 1: Extraction
        logger.info("Step 1: Extracting with retry logic...")
        data = extract_with_retry(url, max_retries=3)

        # Ensure required keys exist
        data.setdefault("unit", {})
        data.setdefault("elements_and_performance_criteria", [])
        data.setdefault("foundation_skills", [])
        data.setdefault("performance_evidence", [])
        data.setdefault("knowledge_evidence", [])
        data.setdefault("assessment_conditions", [])

        # STEP 2: Basic validation
        basic_validate(data)

        # STEP 3: Save into state + file
        state["extracted_uoc_json_output"] = data
        state["uoc_title"] = data.get("unit", {}).get("unit_title")
        state["uoc_code"] = data.get("unit", {}).get("unit_code")

        if save_to_file:
            os.makedirs(os.path.dirname(extract_uoc_file_path), exist_ok=True)
            with open(extract_uoc_file_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            logger.info("Saved to: %s", extract_uoc_file_path)

        # STEP 4: Update validator.json
        # unit_data = state["extracted_uoc_json_output"].get("unit", {})
        # validator_data = {}

        # if os.path.exists("validator.json"):
        #     try:
        #         with open("validator.json", "r", encoding="utf-8") as f:
        #             validator_data = json.load(f)
        #     except json.JSONDecodeError:
        #         validator_data = {}

        # validator_data["uoc_extraction"] = unit_data

        # with open("validator.json", "w", encoding="utf-8") as f:
        #     json.dump(validator_data, f, indent=4, ensure_ascii=False)

        # print("\033[32m--------------------------------------> extract uoc from code completed\033[0m")

        # # STEP 5: Summary
        # print("\n📊 EXTRACTION SUMMARY:")
        # print(f"   Unit: {unit_data.get('unit_code', 'N/A')} - {unit_data.get('unit_title', 'N/A')[:60]}...")
        # print(f"   Elements: {len(data.get('elements_and_performance_criteria', []))}")
        # print(f"   Performance Evidence: {len(data.get('performance_evidence', []))} items")
        # print(f"   Knowledge Evidence: {len(data.get('knowledge_evidence', []))} items")
        # print(f"   Assessment Conditions: {len(data.get('assessment_conditions', []))} items")
        # print(f"   Foundation Skills: {len(data.get('foundation_skills', []))}")

        return state

    except Exception as e:
        logger.error("ERROR in extract_training_unit_details: %s", str(e), exc_info=True)
        error_msg = {"error": str(e)}
        return error_msg
