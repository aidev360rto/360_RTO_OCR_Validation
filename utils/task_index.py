"""
Deterministic index of the assessment items in the uploaded documents.

The validation agents only see the Trainer Guide through file_search, which
returns a limited number of chunks per call. When a chunk is missed the agents
report evidence as "not retrieved" or invent identifiers. This index is built
once, without an LLM, and handed to every agent so that:

  - every Activity / Task / Observation / Case Study is known to exist
    (coverage list, and grounding for cited identifiers);
  - each item carries an evidence-type hint taken from the document's own
    wording ("this activity will / will not require observation", role play,
    simulation, observation checklists);
  - checklist line items are available to match against PCs;
  - simple document defects are detected up front (checklist labelled with
    another activity's ID, near-duplicate checklists).

Parsing is heuristic and fails safe: a document that cannot be parsed, or that
uses an unrecognised layout, simply contributes no items.
"""

import logging
import os
import re
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Item kinds that identify an assessment item. Title-like lines only: the ID must
# be followed by a separator or the end of the line, so prose such as
# "Activity 1 requires..." does not open a new item.
_ITEM_RE = re.compile(
    r"^\s*(?P<kind>Unit Assessment Task|Assessment Task|Practical Task|Practical Activity|UAT|Task|Activity|"
    r"Observation|Case Study|Role[- ]?play|Project|Section)"
    r"\s*(?:#|No\.?|Number)?\s*(?P<id>\d+[A-Za-z]?(?:\.\d+)*|[A-Z])"
    r"(?=\s*(?:$|[:.\-–—)]|\s+[–—-]\s)|\s+(?:Observation\s+)?Checklist\b)"
    r"\s*[:.\-–—)]?\s*(?P<title>.*)$",
    re.IGNORECASE,
)

# Kinds that may be cited as evidence and must exist in the source (grounding).
GROUNDED_KINDS = ("Activity", "Task", "Observation", "Case Study", "Role play", "Project")

_KIND_ALIASES = {
    "unit assessment task": "Task",
    "assessment task": "Task",
    "practical task": "Task",
    "uat": "Task",
    "task": "Task",
    "practical activity": "Activity",
    "activity": "Activity",
    "observation": "Observation",
    "case study": "Case Study",
    "roleplay": "Role play",
    "role-play": "Role play",
    "role play": "Role play",
    "project": "Project",
    "section": "Section",
}

_OBSERVED_RE = re.compile(r"\bwill\s+require\s+(?:an?\s+)?observation", re.IGNORECASE)
_NOT_OBSERVED_RE = re.compile(r"\bwill\s+not\s+require\s+(?:an?\s+)?observation|\bdoes\s+not\s+require\s+(?:an?\s+)?observation", re.IGNORECASE)
_ROLEPLAY_RE = re.compile(r"\brole[- ]?play|\bsimulat(?:ed|ion)\b", re.IGNORECASE)
_THIRD_PARTY_RE = re.compile(r"\bthird[- ]party\b", re.IGNORECASE)
_CHECKLIST_WORD_RE = re.compile(r"\bchecklist\b", re.IGNORECASE)
_CHECKLIST_LABEL_RE = re.compile(r"\s*(?:observation\s+|performance\s+|criteria\s+|assessor\s+)?checklist\b", re.IGNORECASE)
_CHECK_HEADER_RE = re.compile(
    r"^(yes|no|s|ns|s\s*/\s*ns|satisfactory|not satisfactory|unsatisfactory|observed|not observed|"
    r"achieved|not achieved|c|nyc|demonstrated|not demonstrated)\s*[?:]?$",
    re.IGNORECASE,
)

MAX_CHECKLIST_LINES = 25
MAX_LINE_CHARS = 160


def normalize_kind(kind: str) -> str:
    return _KIND_ALIASES.get(re.sub(r"\s+", " ", kind.strip().lower()), kind.strip().title())


def item_key(kind: str, item_id: str) -> str:
    return f"{normalize_kind(kind)} {item_id.strip().upper()}"


def match_item(text: str) -> Optional[Dict[str, str]]:
    line = (text or "").strip().split("\n", 1)[0]
    if not line or len(line) > 200:
        return None
    m = _ITEM_RE.match(line)
    if not m:
        return None
    return {
        "kind": normalize_kind(m.group("kind")),
        "id": m.group("id").upper(),
        "title": m.group("title").strip()[:120],
        # "Activity 2A Observation Checklist" labels a checklist; "Task 7: Knowledge checklist" is an item.
        "is_checklist_label": bool(_CHECKLIST_LABEL_RE.match(m.group("title"))),
    }


def _unique_row_cells(row) -> List[Any]:
    cells, seen = [], set()
    for cell in row.cells:
        if id(cell._tc) in seen:
            continue
        seen.add(id(cell._tc))
        cells.append(cell)
    return cells


def _cell_lines(cell) -> List[str]:
    return [p.text.strip() for p in cell.paragraphs if p.text and p.text.strip()]


def _analyse_table(table) -> Dict[str, Any]:
    """Return the table's text lines, any item labels and, if it is a checklist, its criteria."""
    rows = []
    for row in table.rows:
        rows.append([_cell_lines(c) for c in _unique_row_cells(row)])

    all_lines = [line for row in rows for cell in row for line in cell]
    header_idx = None
    for idx, row in enumerate(rows[:6]):
        cell_texts = [" ".join(c) for c in row]
        if sum(1 for t in cell_texts if _CHECK_HEADER_RE.match(t.strip())) >= 1 and len(row) >= 2:
            header_idx = idx
            break

    header_lines = [line for row in rows[: (header_idx or 0) + 1] for cell in row for line in cell]
    is_checklist = header_idx is not None and (
        any(_CHECKLIST_WORD_RE.search(" ".join(c)) for row in rows[: header_idx + 1] for c in row)
        or len(rows) - header_idx - 1 >= 1
    )

    criteria: List[str] = []
    if is_checklist:
        for row in rows[header_idx + 1:]:
            first = next((c for c in row if c), [])
            for line in first:
                if len(line) >= 6 and not _CHECK_HEADER_RE.match(line):
                    criteria.append(line[:MAX_LINE_CHARS])

    return {"lines": all_lines, "header_lines": header_lines, "is_checklist": is_checklist, "criteria": criteria}


def _new_item(kind: str, item_id: str, title: str, document: str) -> Dict[str, Any]:
    return {
        "key": item_key(kind, item_id),
        "kind": kind,
        "id": item_id,
        "title": title,
        "document": document,
        "observation_stated": None,     # True / False when the document says so explicitly
        "roleplay_or_simulation": False,
        "third_party": False,
        "checklists": [],               # list of criteria lists
    }


def _note_text(item: Optional[Dict[str, Any]], text: str) -> None:
    if not item or not text:
        return
    if _NOT_OBSERVED_RE.search(text):
        item["observation_stated"] = False
    elif _OBSERVED_RE.search(text) and item["observation_stated"] is None:
        item["observation_stated"] = True
    if _ROLEPLAY_RE.search(text):
        item["roleplay_or_simulation"] = True
    if _THIRD_PARTY_RE.search(text):
        item["third_party"] = True


def evidence_type(item: Dict[str, Any]) -> str:
    if item["observation_stated"] is False:
        return "Written (document states no observation)"
    if item["observation_stated"] is True:
        return "Observed (document states observation)" + (" + checklist" if item["checklists"] else "")
    if item["roleplay_or_simulation"]:
        return "Role play / Simulation"
    if item["checklists"]:
        return "Has checklist (observation not stated)"
    return "Unclassified"


def index_document(path: str) -> Dict[str, Any]:
    """Index one .docx. Returns {"document", "items", "issues"}."""
    from docx import Document as load_document
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    name = os.path.basename(path)
    result: Dict[str, Any] = {"document": name, "items": [], "issues": [], "mentions": []}
    if not path.lower().endswith(".docx") or not os.path.exists(path):
        return result

    document = load_document(path)
    items: Dict[str, Dict[str, Any]] = {}
    current: Optional[Dict[str, Any]] = None
    recent_paragraphs: List[str] = []
    mentions: set = set()

    def open_item(match: Dict[str, str]) -> Dict[str, Any]:
        key = item_key(match["kind"], match["id"])
        if key not in items:
            items[key] = _new_item(match["kind"], match["id"], match["title"], name)
        elif match["title"] and not items[key]["title"]:
            items[key]["title"] = match["title"]
        return items[key]

    for child in document.element.body.iterchildren():
        if child.tag == qn("w:p"):
            text = (Paragraph(child, document).text or "").strip()
            if not text:
                continue
            match = match_item(text)
            if match and not match["is_checklist_label"]:
                current = open_item(match)
            _note_text(current, text)
            mentions.update(cited_items(text))
            recent_paragraphs = (recent_paragraphs + [text])[-2:]

        elif child.tag == qn("w:tbl"):
            info = _analyse_table(Table(child, document))
            for line in info["lines"]:
                mentions.update(cited_items(line))
            if info["is_checklist"]:
                if current is not None and current["kind"] != "Section":
                    # A checklist labelled with another item's ID is a copy-paste defect.
                    label_lines = info["header_lines"] + [p for p in recent_paragraphs if _CHECKLIST_WORD_RE.search(p)]
                    for key in (k for line in label_lines for k in cited_items(line)):
                        if key.startswith(current["kind"] + " ") and key != current["key"]:
                            result["issues"].append(
                                f"Checklist under {current['key']} is labelled '{key}' ({name})."
                            )
                            break
                    if info["criteria"]:
                        current["checklists"].append(info["criteria"][:MAX_CHECKLIST_LINES])
                elif current is not None and info["criteria"]:
                    current["checklists"].append(info["criteria"][:MAX_CHECKLIST_LINES])
                for line in info["lines"]:
                    _note_text(current, line)
            else:
                for line in info["lines"]:
                    match = match_item(line)
                    if match and not match["is_checklist_label"]:
                        current = open_item(match)
                    _note_text(current, line)
            recent_paragraphs = []

    result["items"] = list(items.values())
    result["mentions"] = sorted(mentions)
    result["issues"].extend(_duplicate_checklist_issues(result["items"]))
    return result


def _duplicate_checklist_issues(items: List[Dict[str, Any]]) -> List[str]:
    issues = []
    flat = [
        (item["key"], " | ".join(lines).lower())
        for item in items
        for lines in item["checklists"]
        if len(lines) >= 3
    ]
    for i in range(len(flat)):
        for j in range(i + 1, len(flat)):
            if flat[i][0] == flat[j][0]:
                continue
            if SequenceMatcher(None, flat[i][1], flat[j][1]).ratio() >= 0.9:
                issues.append(
                    f"Checklist for {flat[j][0]} is nearly identical to the checklist for {flat[i][0]} "
                    f"(possible copy-paste; check it matches the activity's own requirements)."
                )
    return issues


def build_task_index(file_paths: List[str]) -> Dict[str, Any]:
    """Index every uploaded document. Never raises."""
    documents = []
    for path in file_paths or []:
        try:
            documents.append(index_document(path))
        except Exception as e:
            logger.warning("task_index: could not index %s: %s", path, e)
    return {"documents": documents}


def known_item_keys(task_index: Optional[Dict[str, Any]]) -> Optional[set]:
    """
    Every "<Kind> <ID>" mentioned anywhere in the uploaded documents, or None when
    nothing could be indexed (then citations cannot be checked).
    """
    keys: set = set()
    for doc in (task_index or {}).get("documents") or []:
        keys.update(doc.get("mentions") or [])
        keys.update(item["key"] for item in doc.get("items") or [])
    return keys or None


def render_task_index(task_index: Optional[Dict[str, Any]], max_chars: int = 24000) -> str:
    """Compact text form of the index for agent prompts. Empty string if nothing was found."""
    lines: List[str] = []
    for doc in (task_index or {}).get("documents") or []:
        doc_items = [i for i in doc.get("items") or [] if i["kind"] != "Section"]
        if not doc_items:
            continue
        lines.append(f"Document: {doc['document']}")
        for item in doc_items:
            line = f"- {item['key']}"
            if item["title"]:
                line += f": {item['title']}"
            line += f" | evidence type: {evidence_type(item)}"
            if item["third_party"]:
                line += " | mentions third party"
            for n, criteria in enumerate(item["checklists"], 1):
                line += f" | checklist {n}: " + "; ".join(criteria)
            lines.append(line[:1500])
        for issue in doc.get("issues") or []:
            lines.append(f"! Detected issue: {issue}")
    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n[index truncated]"
    return text


def ruleset_v2_enabled() -> bool:
    """Validation ruleset v2 (task index + client rules) is opt-in via VALIDATION_RULESET=v2."""
    return os.getenv("VALIDATION_RULESET", "v1").strip().lower() == "v2"


# ---------------------------------------------------------
# Post-checks on agent output (ruleset v2)
# ---------------------------------------------------------

_CITED_ITEM_RE = re.compile(
    r"\b(?P<kind>(?:Unit\s+)?(?:Assessment\s+|Practical\s+)?Task|Activity|Observation|Case Study|Role[- ]?play|Project|UAT)"
    r"\s*(?:#|No\.?)?\s*(?P<id>\d+[A-Za-z]?(?:\.\d+)*)\b",
    re.IGNORECASE,
)
_NOT_LOCATED_RE = re.compile(
    r"not\s+(?:been\s+|be\s+)?retrieved|could\s+not\s+be\s+(?:verified|located|retrieved|confirmed)|"
    r"unable\s+to\s+verify|does\s+not\s+expose|not\s+exposed\s+in|evidence\s+not\s+located|"
    r"retrieved\s+(?:excerpt|content|text)s?\s+(?:do|does)\s+not",
    re.IGNORECASE,
)
_STATUS_KEYS = ("status", "mapping_status")


def _block_text(block: Dict[str, Any]) -> str:
    parts = []
    for key, value in block.items():
        if key in _STATUS_KEYS or key == "review_flag":
            continue
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, list):
            parts.extend(v for v in value if isinstance(v, str))
    return "\n".join(parts)


def cited_items(text: str) -> List[str]:
    """Normalised "<Kind> <ID>" references in a piece of text."""
    found = []
    for m in _CITED_ITEM_RE.finditer(text or ""):
        kind = re.sub(r"^(unit\s+)?(assessment\s+|practical\s+)?", "", m.group("kind"), flags=re.IGNORECASE)
        key = item_key(kind, m.group("id"))
        if key not in found:
            found.append(key)
    return found


def review_reasons(text: str, known: Optional[set]) -> List[str]:
    reasons = []
    if _NOT_LOCATED_RE.search(text or ""):
        reasons.append("The AI could not locate the evidence; verify against the documents manually.")
    missing = [key for key in cited_items(text) if known and key not in known]
    if missing:
        reasons.append("Cites " + ", ".join(f"'{x}'" for x in missing) + ", not found in the uploaded documents.")
    return reasons


def annotate_review_flags(output: Any, task_index: Optional[Dict[str, Any]]) -> Any:
    """
    Add `review_flag` to every rated block whose text says evidence could not be
    located, or that cites an Activity/Task/Observation not present in the index.
    Mutates and returns `output`.
    """
    known = known_item_keys(task_index)

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for value in node:
                walk(value)
        elif isinstance(node, dict):
            if any(isinstance(node.get(k), str) for k in _STATUS_KEYS):
                reasons = review_reasons(_block_text(node), known)
                if reasons:
                    node["review_flag"] = " ".join(reasons)
                    # Foundation Skills rows are stored column by column, so a
                    # new key would be dropped; carry the flag in the gaps list.
                    if "skill_id" in node and isinstance(node.get("gaps"), list):
                        node["gaps"].append("Needs human review: " + node["review_flag"])
            for value in node.values():
                if isinstance(value, (dict, list)):
                    walk(value)

    walk(output)
    return output
