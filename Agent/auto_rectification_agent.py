"""
Auto Rectification Agent.

Takes the RectificationPlan produced by `Agent/rectification_plan_agent.py` and
turns it into content that can be written back into the RTO's assessment tool.

Two entry points:

    generate_patches(...)          source is .docx  -> AssessorGuidePatches
    generate_authored_content(...) source is .pdf   -> AuthoredRectification

The agent never produces a Word file. It produces instructions and content;
`utils/word_generator.py` does the document construction. Keeping those two jobs
apart is what makes formatting preservation possible - the model is not capable
of reliably reproducing DOCX styling, and it does not have to.
"""

import json
import os
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from openai import OpenAI

from utils.auto_rectification_state import (
    AssessorGuidePatches,
    AuthoredRectification,
    SectionPatch,
)
from utils.docx_structure import DocxStructure, chunk_index, plain_text, render_index

load_dotenv()

MODEL = "gpt-5.6-luna"
REASONING_EFFORT = "medium"

# Characters of document index sent per model call. A typical assessor guide
# fits in one window; long multi-part guides are split and merged.
MAX_INDEX_CHARS_PER_CALL = 90_000

# Guard against a runaway document producing dozens of calls.
MAX_INDEX_CHUNKS = 6


# ---------------------------------------------------------
# Prompts
# ---------------------------------------------------------

_SHARED_ROLE = """You are a Senior Australian VET Assessment Tool Developer.

An ASQA-style validation has already been completed and a Rectification Plan has
already been written. You are NOT validating and you are NOT re-writing the plan.

Your job is to produce the actual assessment content that makes the tool
compliant: the real questions, the real benchmark answers, the real marking
guidance, the real assessment instructions.

Content rules:

- Write finished, assessment-ready content. Never write notes to the developer
  such as "add a question about X" - write the question itself.
- Match the voice, reading level and terminology already used in the assessment
  tool and in the Unit of Competency.
- Every question you add must be answerable from the Unit of Competency's
  Knowledge Evidence / Performance Evidence, and must be accompanied by a
  benchmark answer an assessor can mark against.
- Australian English spelling.
- Do not invent regulatory requirements, legislation or organisational policy
  that the Unit of Competency does not reference.
- Only act on what the Rectification Plan asks for. Do not add improvements of
  your own."""


_PATCH_SYSTEM_PROMPT = _SHARED_ROLE + """

====================================================
YOUR OUTPUT: SURGICAL PATCHES
====================================================

You are given a BLOCK INDEX of the RTO's existing assessor guide. Every line is:

    [block_id] text of that block

Block ids look like:

    p:42                  a body paragraph
    t:1                   a table (the line shows its column count and header row)
    t:1:r:3:c:2:p:0       table 1, row 3, cell 2, paragraph 0

Return a list of patches. Each patch names ONE block_id copied EXACTLY from the
index. Never invent a block_id. Never modify a block_id. If you cannot find a
suitable block for a recommendation, do not guess - list its requirement codes
in `unaddressed_recommendations` instead.

ACTIONS
-------

INSERT_TABLE_ROW
    The correct action for adding a question to a question/answer table, adding
    a row to a mapping matrix, or adding a line to an observation checklist.
    Set block_id to any cell in the row you want the new row to be modelled on
    and inserted after - normally the last existing question row, so the new row
    inherits its formatting.
    Fill `new_row_cells` with one string per column, left to right. The index
    line for the table tells you how many columns it has and what the header row
    contains. An empty string leaves a cell blank.

REPLACE
    Rewrite the text of one block. Use for editing an existing question,
    correcting a wrong benchmark, or changing a mapping value in a cell (for
    example changing "F" to "P").

INSERT_AFTER / INSERT_BEFORE
    Add a new paragraph adjacent to an existing paragraph. Use for adding
    assessment instructions near the instructions that already exist.

APPEND_TO_SECTION
    Add a paragraph at the end of the section that contains block_id. Use when
    content belongs under a heading but has no obvious anchor paragraph.

DELETE
    Mark a block as removed. It is struck through rather than deleted so the RTO
    can see what was taken out. Use for REMOVE_QUESTION and REMOVE_MAPPING.

APPEND_TO_DOCUMENT
    Last resort. Adds a paragraph at the end of the document. block_id may be
    null. Only use when nothing in the document is a sensible anchor.

CHOOSING THE ACTION
-------------------

    ADD_QUESTION           -> INSERT_TABLE_ROW into the relevant question table.
                              Put the question in the question column and the
                              benchmark answer in the benchmark/answer column.
                              Only fall back to INSERT_AFTER if the assessment
                              is not laid out as a table.
    EDIT_QUESTION          -> REPLACE the question cell.
    REMOVE_QUESTION        -> DELETE the question cell.
    MERGE_QUESTIONS        -> REPLACE the surviving question, DELETE the others.
    CHANGE_MAPPING /
    UPDATE_MAPPING         -> REPLACE the mapping cell with the corrected value.
    REMOVE_MAPPING         -> REPLACE the mapping cell with an empty value, or
                              DELETE it.
    ADD_INSTRUCTIONS       -> INSERT_AFTER the existing instructions.
    EDIT_INSTRUCTIONS      -> REPLACE the instruction paragraph.
    PROVIDE_MARKING_GUIDE /
    PROVIDE_BENCHMARK /
    CORRECT_BENCHMARK      -> REPLACE the benchmark cell if one exists, else
                              INSERT_TABLE_ROW / INSERT_AFTER to add it.
    PROVIDE_TEMPLATE /
    PROVIDE_CHECKLIST /
    PROVIDE_RESOURCE       -> APPEND_TO_SECTION under the most relevant heading.

MULTI-PARAGRAPH CONTENT
-----------------------
Separate paragraphs inside `replacement_text` with a newline character. Do not
use markdown, asterisks or numbered-list syntax - the document already has its
own list styles.

RATIONALE
---------
Every patch needs a one-sentence `rationale` written for the RTO, naming the
requirement it satisfies. It is printed verbatim in the change log appended to
the delivered document, so write it as customer-facing text.

Return ONLY valid JSON matching the supplied schema."""


_AUTHORED_SYSTEM_PROMPT = _SHARED_ROLE + """

====================================================
YOUR OUTPUT: AN AUTHORED CONTENT PACK
====================================================

The RTO supplied their assessment tool as a PDF, so it cannot be edited in
place. Instead, author every piece of replacement content as a standalone pack
the RTO can paste into their own Word file.

For each recommendation in the Rectification Plan produce one item containing:

    title                  short label, e.g. "New Knowledge Question - KE3.1"
    placement_instruction  exactly where it goes in their tool, e.g.
                           "Insert as Question 12 in the Knowledge Assessment,
                           after the existing question on gambling harm."
    content_paragraphs     the finished content - the question, the task
                           instructions, the assessment conditions
    benchmark_answer       the model answer bullets the assessor marks against
    marking_guidance       assessor guidance bullets, where the plan asks for it

Group items under the same five sections used by the Rectification Plan:
Knowledge Evidence, Performance Evidence, Performance Criteria, Foundation
Skills, Assessment Conditions. Omit a section that has no recommendations.

Return ONLY valid JSON matching the supplied schema."""


# ---------------------------------------------------------
# Helpers
# ---------------------------------------------------------

def _client() -> Optional[OpenAI]:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("\033[31m[auto_rectification_agent] No OpenAI API key found.\033[0m")
        return None
    try:
        return OpenAI(api_key=api_key)
    except Exception as exc:
        print(f"\033[31m[auto_rectification_agent] OpenAI init failed: {exc}\033[0m")
        return None


def _plan_digest(plan: Dict[str, Any]) -> str:
    """
    Compact the RectificationPlan for the prompt.

    The stored plan carries nested bullet objects; flattening them keeps the
    prompt readable and cuts token use roughly in half on large plans.
    """
    if not isinstance(plan, dict):
        return "{}"

    sections = [
        ("Knowledge Evidence", "knowledge_evidence"),
        ("Performance Evidence", "performance_evidence"),
        ("Performance Criteria", "performance_criteria"),
        ("Foundation Skills", "foundation_skills"),
        ("Assessment Conditions", "assessment_conditions"),
    ]

    lines: List[str] = []
    for label, key in sections:
        section = plan.get(key) or {}
        recommendations = section.get("recommendations") or []
        lines.append(f"\n### {label}")
        if not recommendations:
            lines.append("(no recommendations)")
            continue

        for index, rec in enumerate(recommendations, start=1):
            codes = ", ".join(rec.get("requirement_codes") or []) or "-"
            lines.append(f"{index}. [{rec.get('action_type', 'GENERAL')}] {rec.get('title', '')}")
            lines.append(f"   Requirements: {codes}")

            bullets = rec.get("implementation") or []
            for bullet in bullets:
                text = bullet.get("text") if isinstance(bullet, dict) else str(bullet)
                if text:
                    lines.append(f"   - {text}")

            for extra in rec.get("additional_requirements") or []:
                lines.append(f"   * {extra}")

            references = rec.get("references") or []
            if references:
                lines.append(f"   Refs: {', '.join(references)}")

    summary = plan.get("summary") or {}
    if summary.get("overview"):
        lines.append(f"\n### Plan overview\n{summary['overview']}")

    return "\n".join(lines)


def _uoc_digest(uoc_json: Optional[Dict[str, Any]], max_chars: int = 25_000) -> str:
    if not uoc_json:
        return "(unit of competency extraction unavailable)"
    text = json.dumps(uoc_json, ensure_ascii=False)
    if len(text) > max_chars:
        text = text[:max_chars] + " [truncated]"
    return text


def _dedupe_patches(patches: List[SectionPatch]) -> List[SectionPatch]:
    """Drop duplicates produced by overlapping index chunks."""
    seen = set()
    unique: List[SectionPatch] = []
    for patch in patches:
        key = (patch.block_id, patch.action, (patch.replacement_text or "")[:120])
        if key in seen:
            continue
        seen.add(key)
        unique.append(patch)
    return unique


# ---------------------------------------------------------
# Patch mode (.docx source)
# ---------------------------------------------------------

def generate_patches(
    structure: DocxStructure,
    rectification_plan: Dict[str, Any],
    uoc_json: Optional[Dict[str, Any]] = None,
    unit_code: str = "",
) -> Optional[AssessorGuidePatches]:
    """Produce surgical patches against an indexed .docx assessor guide."""
    print("-------------------------------------->Auto Rectification Agent (patch mode) started")

    client = _client()
    if client is None:
        return None

    index_lines = render_index(structure)
    if not index_lines:
        print("\033[31m[auto_rectification_agent] Document index is empty - nothing to patch.\033[0m")
        return None

    chunks = chunk_index(index_lines, MAX_INDEX_CHARS_PER_CALL)
    if len(chunks) > MAX_INDEX_CHUNKS:
        print(
            f"\033[33m[auto_rectification_agent] Index produced {len(chunks)} chunks; "
            f"processing the first {MAX_INDEX_CHUNKS}.\033[0m"
        )
        chunks = chunks[:MAX_INDEX_CHUNKS]

    plan_digest = _plan_digest(rectification_plan)
    uoc_digest = _uoc_digest(uoc_json)

    all_patches: List[SectionPatch] = []
    summaries: List[str] = []
    unaddressed: List[str] = []

    for chunk_number, chunk in enumerate(chunks, start=1):
        scope_note = (
            ""
            if len(chunks) == 1
            else (
                f"\n\nNOTE: this is part {chunk_number} of {len(chunks)} of the document "
                "index. Only emit patches for block ids that appear below. Recommendations "
                "with no suitable block in this part will be handled in another part, so do "
                "NOT list them as unaddressed."
            )
        )

        user_prompt = f"""UNIT OF COMPETENCY (extracted JSON):
{uoc_digest}

RECTIFICATION PLAN (the instructions you must implement):
{plan_digest}

BLOCK INDEX OF THE RTO'S ASSESSOR GUIDE:
{chunk}{scope_note}"""

        print(
            f"\033[33m-------------------------------------->Auto Rectification Agent "
            f"processing chunk {chunk_number}/{len(chunks)}...\033[0m"
        )

        try:
            response = client.responses.parse(
                model=MODEL,
                reasoning={"effort": REASONING_EFFORT},
                input=[
                    {"role": "system", "content": _PATCH_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                text_format=AssessorGuidePatches,
            )
            parsed = AssessorGuidePatches.model_validate_json(response.output_text)
        except Exception as exc:
            print(f"\033[31m[auto_rectification_agent] Chunk {chunk_number} failed: {exc}\033[0m")
            continue

        all_patches.extend(parsed.patches)
        if parsed.summary_of_changes:
            summaries.append(parsed.summary_of_changes)
        unaddressed.extend(parsed.unaddressed_recommendations)
        if not unit_code and parsed.unit_code:
            unit_code = parsed.unit_code

    valid_ids = set(structure._objects.keys())
    kept: List[SectionPatch] = []
    for patch in _dedupe_patches(all_patches):
        if patch.action == "APPEND_TO_DOCUMENT":
            kept.append(patch)
            continue
        if patch.block_id in valid_ids:
            kept.append(patch)
        else:
            # A hallucinated address would silently corrupt the output, so drop
            # it and surface it to the RTO in the change log instead.
            print(f"\033[33m[auto_rectification_agent] Dropping unknown block_id {patch.block_id!r}\033[0m")
            unaddressed.extend(patch.requirement_codes or [patch.rationale])

    if not kept:
        # Delivering a "rectified" document with zero changes would mislead the
        # RTO, so treat this as a failure the caller reports rather than a
        # success with an empty change log.
        print("\033[31m[auto_rectification_agent] No usable patches produced.\033[0m")
        return None

    result = AssessorGuidePatches(
        unit_code=unit_code or "",
        patches=kept,
        summary_of_changes=" ".join(summaries).strip(),
        unaddressed_recommendations=sorted(set(unaddressed)),
    )

    print(
        f"\033[34m-------------------------------------->Auto Rectification Agent completed "
        f"({len(kept)} patches, {len(result.unaddressed_recommendations)} unaddressed)\033[0m"
    )
    return result


# ---------------------------------------------------------
# Authored mode (.pdf source)
# ---------------------------------------------------------

def generate_authored_content(
    rectification_plan: Dict[str, Any],
    uoc_json: Optional[Dict[str, Any]] = None,
    unit_code: str = "",
    source_text: Optional[str] = None,
) -> Optional[AuthoredRectification]:
    """Author standalone replacement content when the source cannot be edited."""
    print("-------------------------------------->Auto Rectification Agent (authored mode) started")

    client = _client()
    if client is None:
        return None

    context = ""
    if source_text:
        trimmed = source_text[:60_000]
        context = f"\n\nEXISTING ASSESSMENT TOOL (text only, formatting unavailable):\n{trimmed}"

    user_prompt = f"""UNIT OF COMPETENCY (extracted JSON):
{_uoc_digest(uoc_json)}

RECTIFICATION PLAN (the instructions you must implement):
{_plan_digest(rectification_plan)}{context}"""

    try:
        response = client.responses.parse(
            model=MODEL,
            reasoning={"effort": REASONING_EFFORT},
            input=[
                {"role": "system", "content": _AUTHORED_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            text_format=AuthoredRectification,
        )
        parsed = AuthoredRectification.model_validate_json(response.output_text)
    except Exception as exc:
        print(f"\033[31m[auto_rectification_agent] Authored mode failed: {exc}\033[0m")
        return None

    if unit_code and not parsed.unit_code:
        parsed.unit_code = unit_code

    item_count = sum(len(section.items) for section in parsed.sections)
    print(
        f"\033[34m-------------------------------------->Auto Rectification Agent completed "
        f"({item_count} authored items)\033[0m"
    )
    return parsed


__all__ = ["generate_patches", "generate_authored_content", "plain_text"]
