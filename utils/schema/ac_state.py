from __future__ import annotations

from enum import Enum
from typing import List

from pydantic import BaseModel, Field


class MappingStatus(str, Enum):
    FULLY_MAPPED = "Fully mapped"
    PARTIALLY_MAPPED = "Partially mapped"
    DOES_NOT_MAP = "Does not map"


class EvaluationBlock(BaseModel):
    """
    Common evaluation structure used for:
    - Assessment Instructions
    - Marking Guide
    - Assessment Instrument
    """

    mapped_tasks: str = Field(
        ...,
        description=(
            "Assessment tasks or activities that cover "
            "this assessment condition."
        ),
    )

    status: MappingStatus = Field(
        ...,
        description=(
            "Mapping status: Fully mapped, Partially mapped, "
            "or Does not map."
        ),
    )

    gap: str = Field(
        ...,
        description=(
            "Specific gap identified in the mapping, "
            "or confirmation that there is no gap."
        ),
    )

    recommendations: str = Field(
        ...,
        description=(
            "Recommended changes or additions required "
            "to fully satisfy the assessment condition."
        ),
    )


class ConditionsNode(BaseModel):
    """
    Represents a single Assessment Condition at any
    hierarchy level.

    Level 1: Main assessment condition
    Level 2: Sub-condition
    Level 3: Sub-sub-condition
    """

    number: str = Field(
        ...,
        description=(
            "Hierarchical number of the assessment condition, "
            "e.g. '1', '1.1', or '1.1.1'."
        ),
    )

    heading: str = Field(
        ...,
        description=(
            "Text of the assessment condition at the "
            "current hierarchy level."
        ),
    )

    level: int = Field(
        ...,
        ge=1,
        le=3,
        description=(
            "Hierarchy depth: 1 = main point, "
            "2 = sub-point, 3 = sub-sub-point."
        ),
    )

    assessment_instructions: EvaluationBlock = Field(
        ...,
        description=(
            "Validation of the Assessment Instructions "
            "against this assessment condition."
        ),
    )

    marking_guide: EvaluationBlock = Field(
        ...,
        description=(
            "Validation of the Marking Guide "
            "against this assessment condition."
        ),
    )

    assessment_instrument: EvaluationBlock = Field(
        ...,
        description=(
            "Validation of the Assessment Instrument "
            "against this assessment condition."
        ),
    )

    children: List[ConditionsNode] = Field(
        default_factory=list,
        description=(
            "Optional child assessment conditions. "
            "For example, condition 1 may contain 1.1 and 1.2, "
            "and condition 1.1 may contain 1.1.1."
        ),
    )


class AssessmentConditionsValidation(BaseModel):
    """
    Root schema for Assessment Conditions validation.
    """

    assessment_conditions_validation: List[ConditionsNode] = Field(
        ...,
        description=(
            "Hierarchical list of Assessment Conditions "
            "and their validation results."
        ),
    )