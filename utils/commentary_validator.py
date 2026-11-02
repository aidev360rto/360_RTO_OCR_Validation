"""
Commentary Consistency Validator & Reconciler
Validates agent commentary outputs to ensure description, gaps, status, and recommendations
do not contradict each other or across report sections.
"""

import copy
import logging
from typing import Any, Dict, List, Optional
from utils.text_cleaner import clean_text_artifacts, filter_irrelevant_comments, strip_internal_artifacts

logger = logging.getLogger(__name__)


def normalize_status_string(status: Any) -> str:
    """Normalize status value to standard display format."""
    # A missing status stays empty; reporting it as "Not Applicable" inflated the N/A totals.
    if not status:
        return ""
    s = str(status).strip().lower()
    if "fully" in s:
        return "Fully maps"
    if "partial" in s:
        return "Partially maps"
    if "does not" in s or "doesn't" in s or "none" in s or "not mapped" in s:
        return "Does not map"
    if "not app" in s or "n/a" in s:
        return "Not Applicable"
    return str(status).strip()


def reconcile_section_item(item: Dict[str, Any]) -> Dict[str, Any]:
    """
    Ensure status, description, gaps, and recommendations in an assessment dimension item align consistently.
    """
    if not isinstance(item, dict):
        return item

    status = normalize_status_string(item.get("status") or item.get("mapping_status"))

    raw_gaps = item.get("gaps") or item.get("gap") or ""
    if isinstance(raw_gaps, list):
        gaps_str = " ".join([clean_text_artifacts(str(g)) for g in raw_gaps if g])
    else:
        gaps_str = clean_text_artifacts(str(raw_gaps))

    raw_rec = item.get("recommendation") or item.get("recommendations") or ""
    if isinstance(raw_rec, list):
        rec_str = " ".join([clean_text_artifacts(str(r)) for r in raw_rec if r])
    else:
        rec_str = clean_text_artifacts(str(raw_rec))

    description = filter_irrelevant_comments(item.get("description") or "")
    notes = clean_text_artifacts(item.get("notes") or "")

    # Reconcile status vs gaps
    if status == "Fully maps":
        # If fully maps, gaps should state no gap identified
        if not gaps_str or gaps_str.lower() in ["n/a", "none", "no gap", "no gaps", "no gap identified.", "null", "undefined"]:
            gaps_str = "No gap identified."
        elif "gap" in gaps_str.lower() and "no gap" not in gaps_str.lower():
            gaps_str = "No gap identified."
    elif status in ["Partially maps", "Does not map"]:
        if not gaps_str or gaps_str.lower() in ["no gap identified.", "no gap", "n/a", "none", ""]:
            if status == "Partially maps":
                gaps_str = "Partial coverage identified; requirements need further explicit benchmarking in the assessment documentation."
            else:
                gaps_str = "Requirement is not mapped or evidence is missing in the uploaded assessment document."
        if not rec_str or rec_str.lower() in ["n/a", "none", ""]:
            rec_str = "Update the assessment tool and marking guide to provide clear, explicit evidence for this requirement."

    # Update item fields consistently
    if status and ("status" in item or "mapping_status" not in item):
        item["status"] = status
    if status and "mapping_status" in item:
        item["mapping_status"] = status

    if "description" in item:
        item["description"] = description

    if "gaps" in item:
        item["gaps"] = [gaps_str] if isinstance(item["gaps"], list) else gaps_str
    elif "gap" in item:
        item["gap"] = [gaps_str] if isinstance(item["gap"], list) else gaps_str

    if "recommendations" in item:
        item["recommendations"] = [rec_str] if isinstance(item["recommendations"], list) else rec_str
    elif "recommendation" in item:
        item["recommendation"] = [rec_str] if isinstance(item["recommendation"], list) else rec_str

    if "notes" in item and notes:
        item["notes"] = notes

    return item


def validate_and_reconcile_commentary(results: Dict[str, Any]) -> Dict[str, Any]:
    """
    Validate and reconcile all commentary, statuses, gaps, and text fields across a report payload.
    """
    if not isinstance(results, dict):
        return results

    # Also deep-copies: strips file IDs, citation markers and search traces from every field.
    res = strip_internal_artifacts(copy.deepcopy(results))

    # 1. Validation Mapping (Elements & Performance Criteria)
    if "validation_mapping" in res and isinstance(res["validation_mapping"], list):
        for elem in res["validation_mapping"]:
            if not isinstance(elem, dict):
                continue
            elem["element"] = clean_text_artifacts(elem.get("element"))
            pc_list = elem.get("performance_criteria") or []
            for pc in pc_list:
                if not isinstance(pc, dict):
                    continue
                pc["criteria"] = clean_text_artifacts(pc.get("criteria"))
                for key in ["assessment_instructions", "marking_guide", "assessment_instrument"]:
                    if key in pc and isinstance(pc[key], dict):
                        pc[key] = reconcile_section_item(pc[key])

    # 2. Foundation Skills Mapping
    if "foundation_skills_mapping" in res and isinstance(res["foundation_skills_mapping"], list):
        for fs in res["foundation_skills_mapping"]:
            if not isinstance(fs, dict):
                continue
            fs["skill_name"] = clean_text_artifacts(fs.get("skill_name") or fs.get("skill") or fs.get("name"))
            fs["description"] = filter_irrelevant_comments(fs.get("description") or "")
            reconcile_section_item(fs)

            # Clean validation_notes array or string
            if "validation_notes" in fs and fs["validation_notes"]:
                if isinstance(fs["validation_notes"], list):
                    fs["validation_notes"] = [clean_text_artifacts(n) for n in fs["validation_notes"] if n]
                else:
                    fs["validation_notes"] = clean_text_artifacts(fs["validation_notes"])

    # 3. Performance Evidence Validation
    if "performance_evidence_validation" in res and isinstance(res["performance_evidence_validation"], list):
        for pe in res["performance_evidence_validation"]:
            if not isinstance(pe, dict):
                continue
            pe["evidence"] = clean_text_artifacts(pe.get("evidence") or pe.get("heading"))
            for key in ["assessment_instructions", "marking_guide", "assessment_instrument"]:
                if key in pe and isinstance(pe[key], dict):
                    pe[key] = reconcile_section_item(pe[key])

            sub_list = pe.get("sub_evidence_validations") or []
            for sub in sub_list:
                if not isinstance(sub, dict):
                    continue
                sub["sub_evidence_text"] = clean_text_artifacts(sub.get("sub_evidence_text"))
                for key in ["assessment_instructions", "marking_guide", "assessment_instrument"]:
                    if key in sub and isinstance(sub[key], dict):
                        sub[key] = reconcile_section_item(sub[key])

    # 4. Knowledge Evidence Validation
    def reconcile_ke_node(node: Dict[str, Any]):
        if not isinstance(node, dict):
            return
        node["evidence"] = clean_text_artifacts(node.get("evidence") or node.get("heading"))
        for key in ["assessment_instructions", "marking_guide", "assessment_instrument"]:
            if key in node and isinstance(node[key], dict):
                node[key] = reconcile_section_item(node[key])
        for child in node.get("children") or []:
            reconcile_ke_node(child)

    if "knowledge_evidence_validation" in res and isinstance(res["knowledge_evidence_validation"], list):
        for ke in res["knowledge_evidence_validation"]:
            reconcile_ke_node(ke)

    # 5. Assessment Conditions Validation
    def reconcile_ac_node(node: Dict[str, Any]):
        if not isinstance(node, dict):
            return
        node["condition"] = clean_text_artifacts(node.get("condition") or node.get("heading") or node.get("evidence"))
        for key in ["assessment_instructions", "mapping", "assessment_tool_address"]:
            if key in node and isinstance(node[key], dict):
                node[key] = reconcile_section_item(node[key])
        for child in node.get("children") or []:
            reconcile_ac_node(child)

    if "assessment_conditions_validation" in res and isinstance(res["assessment_conditions_validation"], list):
        for ac in res["assessment_conditions_validation"]:
            reconcile_ac_node(ac)

    return res
