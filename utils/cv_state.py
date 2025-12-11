from typing import List, Optional, Literal
from pydantic import BaseModel

class Finding(BaseModel):
    # Short label to appear before the colon
    label: str                     # e.g. "Lack of clear instructions"
    # Full explanation after the label
    detail: str                    # e.g. "The tasks do not include direct instructions..."
    # Optional: how serious the issue is
    severity: Optional[Literal[
        "fully_maps",
        "partially_maps",
        "does_not_map",
        "not_applicable"
    ]] = None


class SimpleSection(BaseModel):
    heading: str                   # e.g. "Performance Tasks"
    intro: Optional[str] = None    # one sentence like “In addition to…”
    findings: List[Finding]        # bullet points


class SkillFinding(BaseModel):
    skill_name: str                # e.g. "Learning", "Reading"
    detail: str                    # description for that skill
    severity: Optional[Literal[
        "fully_maps",
        "partially_maps",
        "does_not_map",
        "not_applicable"
    ]] = None


class FoundationSkillsSection(BaseModel):
    heading: str                   # "Foundation Skills"
    intro: Optional[str] = None
    skills: List[SkillFinding]

class TrafficLightTotals(BaseModel):
    fully_maps: int = 0
    partially_maps: int = 0
    does_not_map: int = 0
    not_applicable: int = 0


class AssessmentValidationReport(BaseModel):
    elements_and_performance_criteria: SimpleSection
    foundation_skills: FoundationSkillsSection
    performance_evidence: SimpleSection
    knowledge_evidence: SimpleSection
    assessment_conditions: SimpleSection
    traffic_light_totals: TrafficLightTotals
