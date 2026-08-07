from __future__ import annotations

from enum import Enum, IntEnum

from pydantic import BaseModel, ConfigDict, Field


class StrictSchemaModel(BaseModel):
    """Base model compatible with OpenAI strict Structured Outputs."""

    model_config = ConfigDict(extra="forbid")


class MappingStatus(str, Enum):
    FULLY_MAPPED = "Fully mapped"
    PARTIALLY_MAPPED = "Partially mapped"
    DOES_NOT_MAP = "Does Not map"


class KnowledgeLevel(IntEnum):
    MAIN_POINT = 1
    SUB_POINT = 2
    SUB_SUB_POINT = 3


class EvaluationBlock(StrictSchemaModel):
    """Common structure for Assessment Instructions, Marking Guide and Assessment Instrument."""

    mapped_tasks: str = Field(
        ...,
        description="Tasks/questions covering this knowledge evidence point."
    )

    status: MappingStatus = Field(
        ...,
        description='Mapping status ("Fully mapped", "Partially mapped", "Does Not map").'
    )

    gap: str = Field(
        ...,
        description="Description of any missing coverage."
    )

    recommendations: str = Field(
        ...,
        description="Suggested improvements to close the identified gap."
    )


class KnowledgeNode(StrictSchemaModel):
    """Represents a knowledge evidence point at any hierarchy level."""

    number: str = Field(
        ...,
        description="Hierarchical numbering (e.g. 1, 1.1, 1.1.1)."
    )

    heading: str = Field(
        ...,
        description="Knowledge evidence statement."
    )

    level: KnowledgeLevel = Field(
        ...,
        description="Hierarchy level: 1=Main, 2=Sub-point, 3=Sub-sub-point."
    )

    assessment_instructions: EvaluationBlock = Field(
        ...,
        description="Assessment Instructions evaluation."
    )

    marking_guide: EvaluationBlock = Field(
        ...,
        description="Marking Guide evaluation."
    )

    assessment_instrument: EvaluationBlock = Field(
        ...,
        description="Assessment Instrument evaluation."
    )

    children: list["KnowledgeNode"] = Field(
        ...,
        description="Child knowledge evidence points; use an empty list for a leaf node."
    )


class KnowledgeEvidenceValidation(StrictSchemaModel):
    """Root KE result; schema metadata such as `$schema` and `title` is not output data."""

    knowledge_evidence_validation: list[KnowledgeNode] = Field(
        ...,
        description="Hierarchical list of knowledge evidence validation results."
    )


# Resolve recursive references
KnowledgeNode.model_rebuild()
