from enum import Enum
from typing import List

from pydantic import BaseModel, Field


class MappingStatus(str, Enum):
    FULLY_MAPS = "Fully maps"
    PARTIALLY_MAPS = "Partially maps"
    DOES_NOT_MAP = "Does not map"


class PanelDecision(str, Enum):
    PASS = "Pass"
    CONDITIONAL_PASS = "Conditional Pass"
    FAIL = "Fail"


class AssessmentInstructions(BaseModel):
    """Assessment Instructions validation."""

    status: MappingStatus = Field(
        ...,
        description="Overall mapping status."
    )

    description: str = Field(
        ...,
        description="Detailed description of the assessment instructions."
    )

    activity: str = Field(
        default="",
        description="Primary assessment activity and associated questions."
    )

    assessment_activities: List[str] = Field(
        default_factory=list,
        description="All mapped assessment activities/tasks/questions."
    )

    notes: str = Field(
        default="",
        description="Additional notes or observations."
    )

    gaps: str = Field(
        default="",
        description="Gaps identified in the assessment instructions."
    )


class MarkingGuide(BaseModel):
    """Marking Guide validation."""

    status: MappingStatus = Field(
        ...,
        description="Overall mapping status."
    )

    description: str = Field(
        ...,
        description="Detailed description of the marking guide."
    )

    assessment_activities: List[str] = Field(
        default_factory=list,
        description="Relevant assessment activities referenced in the marking guide."
    )

    gaps: str = Field(
        default="",
        description="Gaps identified in the marking guide."
    )

    notes: str = Field(
        default="",
        description="Additional notes."
    )


class AssessmentInstrument(BaseModel):
    """Assessment Instrument validation."""

    status: MappingStatus = Field(
        ...,
        description="Overall mapping status."
    )

    description: str = Field(
        ...,
        description="Detailed description of the assessment instrument."
    )

    tools: str = Field(
        default="",
        description="Assessment tools used (e.g. Observation Checklist, Logbook, Third Party Report)."
    )

    assessment_activities: List[str] = Field(
        default_factory=list,
        description="Assessment activities supported by the instrument."
    )

    gaps: str = Field(
        default="",
        description="Gaps identified in the assessment instrument."
    )

    notes: str = Field(
        default="",
        description="Additional notes."
    )


class PerformanceCriteriaValidation(BaseModel):
    """Validation result for a single Performance Criteria."""

    code: str = Field(
        ...,
        pattern=r"^\d+\.\d+$",
        description="Performance Criteria code (e.g. 1.1, 2.3)."
    )

    criteria: str = Field(
        ...,
        description="Performance Criteria statement."
    )

    assessment_instructions: AssessmentInstructions

    marking_guide: MarkingGuide

    assessment_instrument: AssessmentInstrument

    panel_decision: PanelDecision = Field(
        ...,
        description="Overall validation panel decision."
    )


class ElementValidation(BaseModel):
    """Validation for an Element and all associated Performance Criteria."""

    element: str = Field(
        ...,
        pattern=r"^\d+(\.\d+)? .+",
        description="Element number and statement (e.g. '1 Prepare work area')."
    )

    performance_criteria: List[PerformanceCriteriaValidation] = Field(
        ...,
        description="Performance Criteria belonging to this Element."
    )


class EAPCValidationSchema(BaseModel):
    """Root schema for EAPC validation."""

    validation_mapping: List[ElementValidation] = Field(
        ...,
        description="Element and Performance Criteria validation mapping."
    )