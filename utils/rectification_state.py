"""
Pydantic schema for the Rectification Plan Agent output.

This schema mirrors the structure and writing style observed in
client-provided Rectification Plans. The agent groups implementation
actions by assessment component rather than by validation finding.
"""

from typing import List, Optional, Literal
from pydantic import BaseModel


# ---------------------------------------------------------
# Supporting Models
# ---------------------------------------------------------

class RectificationBullet(BaseModel):
    """
    Supporting bullet points that appear under a recommendation.
    Example:
      - Government concerns with problem gambling
      - Economic costs
      - Commitment to responsible gambling
    """
    text: str


class RectificationRecommendation(BaseModel):
    """
    A single recommendation block.

    One recommendation may apply to multiple requirement IDs.
    Example:
        Change mapping to partial (p)
            -> KE3.1
            -> KE3.2
            -> KE3.3
    """

    action_type: Literal[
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
        "GENERAL"
    ]

    title: str

    requirement_codes: List[str]
    # Example:
    # ["KE3.1"]
    # ["KE6.4.1","KE6.4.2","KE6.4.3"]
    # ["ALL KEs"]
    # ["ALL PCs"]

    implementation: List[RectificationBullet] = []

    additional_requirements: List[str] = []
    # Example:
    # [
    #   "Add marking guide.",
    #   "Add benchmarks.",
    #   "Update mapping."
    # ]

    references: List[str] = []
    # Example:
    # ["Appendix 6", "NCC", "ATV Report"]


# ---------------------------------------------------------
# Section
# ---------------------------------------------------------

class RectificationSection(BaseModel):
    """
    One assessment component.
    """

    section_name: str

    recommendations: List[RectificationRecommendation]

    timeframe: Optional[str] = None
    # "0.5 day"
    # "2 days"


# ---------------------------------------------------------
# Summary
# ---------------------------------------------------------

class RectificationSummary(BaseModel):
    """
    Executive summary.
    """

    overview: str

    key_rectification_areas: List[str]

    estimated_effort: Optional[str] = None


# ---------------------------------------------------------
# Final Output
# ---------------------------------------------------------

class RectificationPlan(BaseModel):
    """
    Client-style Rectification Plan.

    Mirrors the exact ordering used by the client.
    """

    knowledge_evidence: RectificationSection

    performance_evidence: RectificationSection

    performance_criteria: RectificationSection

    foundation_skills: RectificationSection

    assessment_conditions: RectificationSection

    summary: RectificationSummary