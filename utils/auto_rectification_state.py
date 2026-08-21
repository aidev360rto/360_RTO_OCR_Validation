"""
Pydantic schemas for the Auto Rectification Agent.

Two output shapes are supported, because the source assessor guide can arrive
in two very different forms:

1. PATCH MODE  (source is .docx)
   The agent is given a block-addressed index of the uploaded assessor guide
   and returns `AssessorGuidePatches` — a list of surgical edits keyed by
   `block_id`. `utils/word_generator.py` applies those edits to a copy of the
   original file so all fonts, headers, footers and table formatting survive.

2. AUTHORED MODE  (source is .pdf — no editable structure available)
   The agent cannot perform surgery, so it authors the replacement content
   outright and returns `AuthoredRectification`. `word_generator.py` renders
   that into a clean, new Word document that the RTO pastes into their tool.

Both modes are driven by the same input: the RectificationPlan produced by
`Agent/rectification_plan_agent.py` (see `utils/rectification_state.py`).
"""

from typing import List, Literal, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------
# Shared vocabulary
# ---------------------------------------------------------

# Mirrors RectificationRecommendation.action_type so a patch can always be
# traced back to the recommendation that produced it.
SourceActionType = Literal[
    "ADD_QUESTION",
    "EDIT_QUESTION",
    "REMOVE_QUESTION",
    "MERGE_QUESTIONS",
    "CHANGE_MAPPING",
    "REMOVE_MAPPING",
    "UPDATE_MAPPING",
    "ADD_INSTRUCTIONS",
    "EDIT_INSTRUCTIONS",
    "PROVIDE_MARKING_GUIDE",
    "PROVIDE_BENCHMARK",
    "PROVIDE_TEMPLATE",
    "PROVIDE_CHECKLIST",
    "PROVIDE_RESOURCE",
    "CORRECT_BENCHMARK",
    "GENERAL",
]


# ---------------------------------------------------------
# 1. PATCH MODE
# ---------------------------------------------------------

class SectionPatch(BaseModel):
    """
    One surgical edit against the uploaded .docx.

    `block_id` is an address handed to the model by
    `utils/docx_structure.extract_docx_structure()`. The model never invents
    one — it copies an id verbatim from the supplied index. This is why we do
    NOT ask the model to reproduce the original text for matching: run splits,
    smart quotes and non-breaking spaces make exact string matching unreliable.
    """

    block_id: Optional[str] = None
    # "p:42"                      -> top-level paragraph 42
    # "t:1:r:3:c:2:p:0"           -> table 1, row 3, cell 2, paragraph 0
    # Required for every action except APPEND_TO_DOCUMENT.

    action: Literal[
        "REPLACE",              # rewrite the text of this block
        "INSERT_AFTER",         # add a new paragraph after this block
        "INSERT_BEFORE",        # add a new paragraph before this block
        "DELETE",               # mark this block struck-through (never hard-removed)
        "APPEND_TO_SECTION",    # add a paragraph at the end of this block's heading section
        "INSERT_TABLE_ROW",     # clone this row's formatting and insert a new filled row after it
        "APPEND_TO_DOCUMENT",   # add a paragraph at the very end of the body
    ]

    replacement_text: Optional[str] = Field(
        default=None,
        description=(
            "The new content. Required for REPLACE, INSERT_AFTER, INSERT_BEFORE, "
            "APPEND_TO_SECTION and APPEND_TO_DOCUMENT. Must be finished, "
            "assessment-ready prose — never a note to the developer. "
            "Use '\n' to split into multiple paragraphs."
        ),
    )

    new_row_cells: List[str] = Field(
        default_factory=list,
        description=(
            "Cell values, left to right, for INSERT_TABLE_ROW. Must contain one "
            "entry per column in the cloned row. Use an empty string to leave a "
            "cell blank."
        ),
    )

    highlight: bool = True
    # True  -> yellow highlight (added / edited content)
    # DELETE always renders as strikethrough regardless of this flag.

    requirement_codes: List[str] = Field(
        default_factory=list,
        description="Requirement ids this change satisfies, e.g. ['KE3.1', 'PE2'].",
    )

    source_action_type: SourceActionType = "GENERAL"

    rationale: str = Field(
        description=(
            "One sentence, written for the RTO, explaining why this change was "
            "made. Appears verbatim in the Schedule of AI Rectifications."
        )
    )


class AssessorGuidePatches(BaseModel):
    """Complete patch set for one assessor guide."""

    unit_code: str
    patches: List[SectionPatch] = Field(default_factory=list)
    summary_of_changes: str
    unaddressed_recommendations: List[str] = Field(
        default_factory=list,
        description=(
            "Requirement codes from the rectification plan that could not be "
            "applied to this document — for example because the relevant "
            "assessment instrument does not exist in the uploaded file. These "
            "are reported to the RTO rather than silently dropped."
        ),
    )


# ---------------------------------------------------------
# 2. AUTHORED MODE (PDF fallback)
# ---------------------------------------------------------

class AuthoredItem(BaseModel):
    """One piece of ready-to-use replacement content."""

    title: str
    requirement_codes: List[str] = Field(default_factory=list)
    source_action_type: SourceActionType = "GENERAL"

    placement_instruction: str = Field(
        description=(
            "Where in the existing assessment tool this content belongs, e.g. "
            "'Insert as Question 12 in the Knowledge Assessment'."
        )
    )

    content_paragraphs: List[str] = Field(
        default_factory=list,
        description="The new assessment content itself — question text, task instructions, conditions.",
    )

    benchmark_answer: List[str] = Field(
        default_factory=list,
        description="Benchmark / model answer bullets the assessor marks against. Empty if not applicable.",
    )

    marking_guidance: List[str] = Field(
        default_factory=list,
        description="Assessor marking guidance bullets. Empty if not applicable.",
    )


class AuthoredSection(BaseModel):
    section_name: str
    items: List[AuthoredItem] = Field(default_factory=list)


class AuthoredRectification(BaseModel):
    """Full authored content pack, used when the source could not be edited in place."""

    unit_code: str
    summary_of_changes: str
    sections: List[AuthoredSection] = Field(default_factory=list)
