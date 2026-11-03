import json
from typing import List, Optional, TypedDict
from typing  import List 
from pydantic import BaseModel, Field

class InputState(TypedDict):
    """Input state schema for the entire workflow"""
    #for uoc
    uoc_file_path: Optional[str]
    extract_uoc_file_path: str ="TempData/uoc_extraction_result.json"
    uoc_code: Optional[str]
    uoc_title: Optional[str]
    uoc_code_is_true:Optional[bool]    
    
    #for tg
    tg_file_path: List[str]
    store_name: Optional[str]
    expiry_days: Optional[int]
    
    #for industry context
    industry_context: Optional[str]

    # DB identifiers for processing
    document_id: Optional[str]
    processing_run_id: str | None 
    is_demo: bool = False

    # Rectification mode: pass prior assessment data and flag agents to re-evaluate
    is_rectification: Optional[bool]
    prior_assessment: Optional[dict]
    extracted_uoc_json_output: Optional[dict]



class OutputState(TypedDict):
    """Output state schema for the entire workflow"""    
    #for uoc
    tg_file_path:List[str]
    extracted_uoc_text: Optional[str]
    extracted_uoc_json_output: Optional[json]
    uoc_code_is_true:Optional[bool] 
    uoc_code: Optional[str]
    uoc_title: Optional[str]  
    summary_report:Optional[str]
    task_index: Optional[dict]

    #for tg
    vector_store_id: Optional[str]
    file_counts: Optional[dict]
    status: Optional[str]
    error: Optional[str]
    
    #for industry context
    industry_context: Optional[str] 


    #for eapc agent
    eapc_agent_output: Optional[json]

    #for fs agent
    fs_agent_output: Optional[json]

    #for pe agent
    pe_agent_output: Optional[json]

    #for ke agent 
    ke_agent_output: Optional[json]
    ke_agent_retries: Optional[int]

    #for ac agent
    ac_agent_output: Optional[json]

    # for cv agent
    cv_agent_output: Optional[json]

    # for mapping agent
    mapping_agent_output: Optional[str]

    # for rectification plan agent
    rectification_plan_output: Optional[json]


    #for aqf agent
    # aqf_agent_output: Optional[json]
    
    # DB identifiers for processing
    document_id: Optional[str]
    processing_run_id: str 
    is_demo: bool = False

    # Rectification mode
    is_rectification: Optional[bool]
    prior_assessment: Optional[dict]




    
class OverallAgentState(TypedDict):
    """Unified state schema for the entire workflow"""
    #for uoc
    uoc_file_path: Optional[str]
    extract_uoc_file_path: str="TempData/uoc_extraction_result.json"
    uoc_code: Optional[str]
    
    #for tg
    tg_file_path: List[str]
    store_name: Optional[str]
    expiry_days: Optional[int]    
    
    #for uoc
    extracted_uoc_text: Optional[str]
    extracted_uoc_json_output: Optional[json]
    
    #for tg
    vector_store_id: Optional[str]
    file_counts: Optional[dict]
    


# 🔹 Basic Unit Metadata
class UnitInfo(BaseModel):
    modification_history: str
    application: str
    unit_sector: str
    unit_code: str
    unit_title: str

# 🔹 Elements and Performance Criteria
class ElementAndCriteria(BaseModel):
    element: str
    performance_criteria: List[str]

# 🔹 Foundation Skills
class FoundationSkill(BaseModel):
    skill: str
    description: str

# 🔹 Performance Evidence
class PerformanceEvidence(BaseModel):
    evidence: str = Field(..., description="Main evidence point")
    sub_evidence: List[str] = Field(default_factory=list, description="Sub-points under this evidence (can be empty)")

# 🔹 Knowledge Evidence
class KnowledgeEvidence(BaseModel):
    major_point: str = Field(..., description="Main knowledge point")
    sub_point: List[str] = Field(default_factory=list, description="Sub-points under this knowledge area (can be empty)")

# 🔹 Assessment Conditions
class AssessmentConditions(BaseModel):
    major_point: str = Field(..., description="Main assessment condition")
    sub_point: List[str] = Field(default_factory=list, description="Sub-points under this condition (can be empty)")

# 🔹 Unified Final Schema
class ExtractSchema(BaseModel):
    unit: UnitInfo
    elements_and_performance_criteria: List[ElementAndCriteria]
    foundation_skills: List[FoundationSkill]
    performance_evidence: List[PerformanceEvidence]  # ✅ FIXED: Removed nested List
    knowledge_evidence: List[KnowledgeEvidence]      # ✅ FIXED: Removed nested List
    assessment_conditions: List[AssessmentConditions] # ✅ FIXED: Removed nested List

from pydantic import BaseModel
from typing import List, Optional

class AssessmentInstructions(BaseModel):
    status: str
    description: str
    gaps: str
    notes: str

class MarkingGuide(BaseModel):
    status: str
    description: str
    gaps: str
    notes: str

class AssessmentInstrument(BaseModel):
    status: str
    description: str
    tools: str
    notes: str

class PerformanceCriterion(BaseModel):
    criteria: str
    assessment_instructions: AssessmentInstructions
    marking_guide: MarkingGuide
    assessment_instrument: AssessmentInstrument

class ElementMapping(BaseModel):
    element: str
    performance_criteria: List[PerformanceCriterion]

class ValidationMapping(BaseModel):
    validation_mapping: List[ElementMapping]
