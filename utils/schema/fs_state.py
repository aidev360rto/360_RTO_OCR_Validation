from enum import Enum
from typing import List

from pydantic import BaseModel, Field


class MappingStatus(str, Enum):
    FULLY_MAPS = "Fully maps"
    PARTIALLY_MAPS = "Partially maps"
    DOESNT_MAP = "Doesn't Map"


class FoundationSkillItem(BaseModel):
    """Represents a single Foundation Skill validation result."""

    skill_id: str = Field(
        ...,
        pattern=r"^[0-9]+(\.[0-9]+)?$",
        description="Foundation Skill identifier (e.g. 1, 2, 3.1)."
    )

    skill_name: str = Field(
        ...,
        description="Name of the Foundation Skill."
    )

    description: str = Field(
        ...,
        description="Description of the Foundation Skill."
    )

    mapping_status: MappingStatus = Field(
        ...,
        description="Overall mapping status."
    )

    gaps: List[str] = Field(
        default_factory=list,
        description="List of identified gaps. Empty if fully mapped."
    )

    assessment_activities: List[str] = Field(
        default_factory=list,
        description="Assessment activities/tasks addressing this Foundation Skill."
    )

    validation_notes: List[str] = Field(
        default_factory=list,
        description=(
            "Bullet point validation analysis, identified gaps, and "
            "recommendations. If fully mapped, contains a short confirmation "
            "of alignment."
        )
    )


class FoundationSkillsMapping(BaseModel):
    """Root schema for Foundation Skills validation."""

    foundation_skills_mapping: List[FoundationSkillItem] = Field(
        ...,
        description="List of Foundation Skills mapping results."
    )