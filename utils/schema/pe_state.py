from enum import Enum
from typing import List

from pydantic import BaseModel, Field


class MappingStatus(str, Enum):
    FULLY_MAPS = "Fully maps"
    PARTIALLY_MAPS = "Partially maps"
    DOES_NOT_MAP = "Does not map"


class SourceReference(BaseModel):
    """Audit trail for retrieved evidence."""

    document_name: str = Field(
        ...,
        description="Source document name."
    )

    section: str = Field(
        default="",
        description="Section within the document."
    )

    page: str = Field(
        default="",
        description="Page number."
    )

    identifier: str = Field(
        ...,
        description="Task/question/checklist identifier (e.g. Task 2, Observation 3, Q4a)."
    )


class ExamplesCount(BaseModel):
    """Counts of examples identified during validation."""

    plural_examples_found: int = Field(
        default=0,
        description="Number of plural examples identified."
    )

    range_examples_found: int = Field(
        default=0,
        description="Number of 'range of' examples identified."
    )


class AssessmentInstructions(BaseModel):
    """Assessment Instructions validation."""

    mapping_status: MappingStatus = Field(
        ...,
        description="Overall mapping status."
    )

    mapped_tasks: List[str] = Field(
        default_factory=list,
        description="Assessment task identifiers mapped to this evidence."
    )

    examples_count: ExamplesCount = Field(
        default_factory=ExamplesCount,
        description="Plural/range example counts."
    )

    gap: str = Field(
        ...,
        description="Specific mapping gap or 'There is no gap.'"
    )

    recommendation: str = Field(
        ...,
        description="Suggested improvement. Should be empty when fully mapped."
    )

    structured_reasoning_summary: str = Field(
        default="",
        description="Short reasoning summary (2–4 concise points)."
    )


class MarkingGuide(BaseModel):
    """Marking Guide validation."""

    mapping_status: MappingStatus

    source: str = Field(
        ...,
        description="Document containing the marking guide."
    )

    gap: str

    recommendation: str


class AssessmentInstrument(BaseModel):
    """Assessment Instrument validation."""

    mapping_status: MappingStatus

    evidence_gathering_tool: str = Field(
        ...,
        description="Evidence gathering tool (e.g. Observation Checklist)."
    )

    gap: str

    recommendation: str


class SubEvidenceValidation(BaseModel):
    """Validation for an individual sub-evidence point."""

    sub_evidence_text: str = Field(
        ...,
        description="Sub-evidence statement."
    )

    source_references: List[SourceReference] = Field(
        default_factory=list,
        description="Supporting retrieval references."
    )

    assessment_instructions: AssessmentInstructions

    marking_guide: MarkingGuide

    assessment_instrument: AssessmentInstrument


class PerformanceEvidenceItem(BaseModel):
    """Validation for a single Performance Evidence item."""

    evidence: str = Field(
        ...,
        description="Main Performance Evidence statement."
    )

    sub_evidence: List[str] = Field(
        default_factory=list,
        description="Optional sub-evidence statements."
    )

    source_references: List[SourceReference] = Field(
        default_factory=list,
        description="Audit trail references."
    )

    assessment_instructions: AssessmentInstructions

    marking_guide: MarkingGuide

    assessment_instrument: AssessmentInstrument

    sub_evidence_validations: List[SubEvidenceValidation] = Field(
        default_factory=list,
        description="Validation results for each sub-evidence item."
    )


class PerformanceEvidenceValidation(BaseModel):
    """Root schema for Performance Evidence validation."""

    performance_evidence_validation: List[PerformanceEvidenceItem] = Field(
        ...,
        description="List of validated Performance Evidence items."
    )