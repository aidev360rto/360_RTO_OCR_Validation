"""
Item-level verdicts for the validation report.

Every aggregate in the report (traffic-light totals, summary-row ratings) is
derived here from the detailed item statuses, so the summary can never
contradict the detail:
  - an item's verdict is the lowest status found on the item or any of its
    sub-items (a group row takes the lowest rating of its children);
  - totals count one verdict per assessed item, not one per artefact column.
"""

import logging
import re
from typing import Any, Dict, Iterator, List, Optional, Tuple

logger = logging.getLogger(__name__)

FULLY = "fully_maps"
PARTIAL = "partially_maps"
DOES_NOT = "does_not_map"
NOT_APPLICABLE = "not_applicable"

# Higher rank = worse. N/A only wins when nothing else is present.
_RANK = {NOT_APPLICABLE: 0, FULLY: 1, PARTIAL: 2, DOES_NOT: 3}
_STATUS_KEYS = ("status", "mapping_status")


def normalize_status_key(raw: Any) -> str:
    """Map any agent's status wording to fully_maps / partially_maps / does_not_map / not_applicable."""
    s = str(raw or "").strip().lower()
    if not s:
        return ""
    if "not applicable" in s or s in ("n/a", "na"):
        return NOT_APPLICABLE
    if "fully" in s:
        return FULLY
    if "partial" in s:
        return PARTIAL
    if "not map" in s or "does not" in s or "doesn't" in s or "does_not" in s:
        return DOES_NOT
    return ""


def _worst(current: str, candidate: str) -> str:
    if not candidate:
        return current
    if not current or _RANK[candidate] > _RANK[current]:
        return candidate
    return current


def item_verdict(item: Any) -> str:
    """Lowest status anywhere in the item: its artefact blocks, sub-evidence and children."""
    verdict = ""
    if isinstance(item, list):
        for value in item:
            verdict = _worst(verdict, item_verdict(value))
    elif isinstance(item, dict):
        for key in _STATUS_KEYS:
            if isinstance(item.get(key), str):
                verdict = _worst(verdict, normalize_status_key(item[key]))
        for value in item.values():
            if isinstance(value, (dict, list)):
                verdict = _worst(verdict, item_verdict(value))
    return verdict


def _leading_number(text: Any) -> str:
    match = re.match(r"\s*(?:element\s*)?(\d+)", str(text or ""), re.IGNORECASE)
    return match.group(1) if match else ""


def _walk_nodes(nodes: Any) -> Iterator[Dict[str, Any]]:
    for node in nodes or []:
        if isinstance(node, dict):
            yield node
            yield from _walk_nodes(node.get("children"))


def _performance_criteria(combined: Dict[str, Any]) -> Iterator[Tuple[str, Dict[str, Any]]]:
    for e_idx, element in enumerate(combined.get("validation_mapping") or []):
        if not isinstance(element, dict):
            continue
        element_no = _leading_number(element.get("element")) or str(e_idx + 1)
        for p_idx, pc in enumerate(element.get("performance_criteria") or []):
            if isinstance(pc, dict):
                code = str(pc.get("code") or "").strip() or f"{element_no}.{p_idx + 1}"
                yield code, pc


def _top_level_items(combined: Dict[str, Any]) -> Iterator[Any]:
    """One entry per assessed item, in the granularity used for totals."""
    for _, pc in _performance_criteria(combined):
        yield pc
    for key in ("foundation_skills_mapping", "performance_evidence_validation",
                "knowledge_evidence_validation", "assessment_conditions_validation"):
        for item in combined.get(key) or []:
            if isinstance(item, dict):
                yield item


def compute_item_totals(combined: Dict[str, Any]) -> Dict[str, int]:
    """Traffic-light totals with one verdict per item (PC, FS skill, PE item, KE point, AC)."""
    totals = {FULLY: 0, PARTIAL: 0, DOES_NOT: 0, NOT_APPLICABLE: 0}
    for item in _top_level_items(combined or {}):
        verdict = item_verdict(item)
        if verdict:
            totals[verdict] += 1
    return totals


def build_verdict_index(combined: Dict[str, Any]) -> Dict[Tuple[str, str], str]:
    """Map (prefix, identifier) e.g. ("PC", "1.2"), ("KE", "8") to the item verdict."""
    index: Dict[Tuple[str, str], str] = {}

    for code, pc in _performance_criteria(combined):
        index[("PC", code)] = item_verdict(pc)

    for p_idx, item in enumerate(combined.get("performance_evidence_validation") or []):
        if not isinstance(item, dict):
            continue
        index[("PE", str(p_idx + 1))] = item_verdict(item)
        for s_idx, sub in enumerate(item.get("sub_evidence_validations") or []):
            index[("PE", f"{p_idx + 1}.{s_idx + 1}")] = item_verdict(sub)

    for prefix, key in (("KE", "knowledge_evidence_validation"), ("AC", "assessment_conditions_validation")):
        for node in _walk_nodes(combined.get(key)):
            number = str(node.get("number") or "").strip().rstrip(".")
            if number:
                index[(prefix, number)] = item_verdict(node)

    return {k: v for k, v in index.items() if v}


_ID_TOKEN = re.compile(
    r"\b(PC|PE|KE|AC)s?\b|(\d+(?:\.\d+)*)(?:\s*[-–]\s*(\d+(?:\.\d+)*))?",
    re.IGNORECASE,
)


def _expand_range(start: str, end: Optional[str]) -> List[str]:
    if not end:
        return [start]
    s, e = start.split("."), end.split(".")
    if len(s) == len(e) and s[:-1] == e[:-1]:
        first, last = int(s[-1]), int(e[-1])
        if 0 <= last - first <= 50:
            return [".".join(s[:-1] + [str(n)]) for n in range(first, last + 1)]
    return [start, end]


def referenced_ids(detail: Any) -> List[Tuple[str, str]]:
    """Identifiers a summary bullet starts with, e.g. "PC 1.1-1.3, 2.1: ..." -> PC 1.1, 1.2, 1.3, 2.1."""
    text = str(detail or "")
    if ":" not in text:
        return []
    head = text.split(":", 1)[0]
    if len(head) > 200:
        return []
    refs: List[Tuple[str, str]] = []
    prefix = None
    for match in _ID_TOKEN.finditer(head):
        if match.group(1):
            prefix = match.group(1).upper()
        elif prefix:
            refs.extend((prefix, i) for i in _expand_range(match.group(2), match.group(3)))
    return refs


def reconcile_summary(cv_report: Any, combined: Dict[str, Any]) -> Any:
    """
    Make the summary (cv_agent output) agree with the detailed item statuses:
    recompute totals, and set each summary bullet's severity to the lowest
    verdict of the items it references. Bullets whose identifiers cannot be
    resolved keep the model's severity.
    """
    if not isinstance(cv_report, dict) or not isinstance(combined, dict):
        return cv_report

    totals = compute_item_totals(combined)
    if sum(totals.values()):
        cv_report["traffic_light_totals"] = totals

    index = build_verdict_index(combined)
    fs_by_name = {
        str(fs.get("skill_name") or "").strip().lower(): item_verdict(fs)
        for fs in combined.get("foundation_skills_mapping") or []
        if isinstance(fs, dict) and fs.get("skill_name")
    }

    for section_key, section in cv_report.items():
        if not isinstance(section, dict):
            continue
        for finding in (section.get("findings") or []) + (section.get("skills") or []):
            if not isinstance(finding, dict):
                continue
            verdict = ""
            for ref in referenced_ids(finding.get("detail")):
                verdict = _worst(verdict, index.get(ref, ""))
            if not verdict and finding.get("skill_name"):
                verdict = fs_by_name.get(str(finding["skill_name"]).strip().lower(), "")
            if verdict and verdict != finding.get("severity"):
                logger.info(
                    "Summary severity corrected in %s: %r -> %r (%s)",
                    section_key, finding.get("severity"), verdict, str(finding.get("detail"))[:80],
                )
                finding["severity"] = verdict

    return cv_report
