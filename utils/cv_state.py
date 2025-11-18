from typing import List, Optional, Literal
from pydantic import BaseModel

class Finding(BaseModel):
    # Short label to appear before the colon
    label: str                     # e.g. "Lack of clear instructions"
    # Full explanation after the label
    detail: str                    # e.g. "The tasks do not include direct instructions..."
    # Optional: how serious the issue is
    severity: Optional[Literal[
        "strength",
        "minor_issue",
        "partial_gap",
        "complete_gap"
    ]] = None


class SimpleSection(BaseModel):
    heading: str                   # e.g. "Performance Tasks"
    intro: Optional[str] = None    # one sentence like “In addition to…”
    findings: List[Finding]        # bullet points


class SkillFinding(BaseModel):
    skill_name: str                # e.g. "Learning", "Reading"
    detail: str                    # description for that skill
    severity: Optional[Literal[
        "strength",
        "minor_issue",
        "partial_gap",
        "complete_gap"
    ]] = None


class FoundationSkillsSection(BaseModel):
    heading: str                   # "Foundation Skills"
    intro: Optional[str] = None
    skills: List[SkillFinding]


class AssessmentValidationReport(BaseModel):
    performance_tasks: SimpleSection
    marking_guide: SimpleSection
    foundation_skills: FoundationSkillsSection
    knowledge_assessment: SimpleSection
    assessment_conditions: SimpleSection
