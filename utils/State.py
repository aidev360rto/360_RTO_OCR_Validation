import json
from typing import List, Optional, TypedDict

# class ExtractedTextUoc(TypedDict):
#     uoc_file_path: List[str]
#     extracted_text: Optional[str]
#     json_output: Optional[str]


# class VectorStoreState(TypedDict):
#     """State schema for LangGraph vector store workflow"""
#     file_paths: List[str]
#     store_name: Optional[str]
#     expiry_days: Optional[int] 
#     vector_store_id: Optional[str]
#     status: Optional[str]
#     error: Optional[str]
#     file_counts: Optional[dict]        


# class EAPC_Agent_State(TypedDict):
#     """State schema for EAPC Agent"""
#     element_text: Optional[str]
#     vector_store_id: Optional[str]
    
#     eapc_agent_output: Optional[str]




class InputState(TypedDict):
    """Input state schema for the entire workflow"""
    #for uoc
    uoc_file_path: Optional[str]
    extract_uoc_file_path: str ="TempData/uoc_extraction_result.json"
    uoc_code: Optional[str]
    uoc_code_is_true:Optional[bool]    
    
    #for tg
    tg_file_path: str
    store_name: Optional[str]
    expiry_days: Optional[int]  

    
         



class OutputState(TypedDict):
    """Output state schema for the entire workflow"""    
    #for uoc
    extracted_uoc_text: Optional[str]
    extracted_uoc_json_output: Optional[json]
    uoc_code_is_true:Optional[bool]    
    
    #for tg
    vector_store_id: Optional[str]
    file_counts: Optional[dict]
    status: Optional[str]
    error: Optional[str] 


    #for eapc agent
    eapc_agent_output: Optional[json]



    
class OverallAgentState(TypedDict):
    """Unified state schema for the entire workflow"""
    #for uoc
    uoc_file_path: Optional[str]
    extract_uoc_file_path: str="TempData/uoc_extraction_result.json"
    uoc_code: Optional[str]
    
    #for tg
    tg_file_path: str
    store_name: Optional[str]
    expiry_days: Optional[int]    
    
    #for uoc
    extracted_uoc_text: Optional[str]
    extracted_uoc_json_output: Optional[json]
    
    #for tg
    vector_store_id: Optional[str]
    file_counts: Optional[dict]
    
