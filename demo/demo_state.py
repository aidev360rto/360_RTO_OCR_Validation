"""
Demo State Schemas
TypedDict schemas for demo pipeline - minimal state for EAPC-only execution.
"""

from typing import Optional, TypedDict
import json


class DemoInputState(TypedDict):
    """Input state schema for demo workflow (EAPC-only)"""
    # UoC related
    uoc_file_path: Optional[str]
    extract_uoc_file_path: str
    uoc_code: Optional[str]
    uoc_title: Optional[str]
    uoc_code_is_true: Optional[bool]
    
    # Trainer Guide related
    tg_file_path: str
    store_name: Optional[str]
    expiry_days: Optional[int]
    
    # Industry context
    industry_context: Optional[str]
    
    # Demo session tracking
    demo_session_id: str


class DemoOutputState(TypedDict):
    """Output state schema for demo workflow (EAPC-only)"""
    # UoC outputs
    tg_file_path: str
    extracted_uoc_text: Optional[str]
    extracted_uoc_json_output: Optional[dict]
    uoc_code_is_true: Optional[bool]
    uoc_code: Optional[str]
    uoc_title: Optional[str]
    summary_report: Optional[str]
    
    # TG outputs
    vector_store_id: Optional[str]
    file_counts: Optional[dict]
    status: Optional[str]
    error: Optional[str]
    
    # Industry context
    industry_context: Optional[str]
    
    # EAPC agent output (demo result)
    eapc_agent_output: Optional[dict]
    
    # Demo session tracking
    demo_session_id: str
