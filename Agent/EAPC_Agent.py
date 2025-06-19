import os
import time
from openai import OpenAI
from utils.State import OutputState
from scr.prompts.prompt2 import EAPC_Agent_Instruction, EAPC_Agent_prompt
import json


def run_validation_mapping_tool(state:OutputState)->OutputState:
    print("-------------------------------------->run_validation_mapping_tool started")
    if not state:
        return  None

    vector_store_id=state.get("vector_store_id")
    element_text=state.get("extracted_uoc_json_output")
    # print("-------------------------------------->run_validation_mapping_tool element_text",element_text)
    parsed_json = element_text
    element_text=parsed_json["elements_and_performance_criteria"]
    unit_text=parsed_json["unit"]
    # print("-------------------------------------->run_validation_mapping_tool element_text",element_text)
    # Initialize OpenAI client
    try:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
                return None
        client = OpenAI(api_key=api_key)
    except Exception:
        return None
    
    try:
        # Create assistant
        print("\033[33m-------------------------------------->Creating assistant...\033[0m")
        assistant = client.beta.assistants.create(
            name="Validation Mapping Tool - Assessment Validator",
            instructions=EAPC_Agent_Instruction(),
            model="o3-mini-2025-01-31",    
            tools=[{"type": "file_search"}],
            tool_resources={
                "file_search": {
                    "vector_store_ids": [vector_store_id]
                }
            }
        )
        
        # Create thread with user message
        print("\033[33m-------------------------------------->Creating thread...\033[0m")
        thread = client.beta.threads.create(
            messages=[{   
                "role": "user",
                "content": EAPC_Agent_prompt(elements_text=element_text,unit_text=unit_text)
            }]
        )
        
        # Start the run
        print("\033[33m-------------------------------------->Starting run...\033[0m")
        run = client.beta.threads.runs.create(
            thread_id=thread.id,
            assistant_id=assistant.id,
        )
        
        # Poll for completion
        print("\033[33m-------------------------------------->Polling for completion...\033[0m")
        max_wait = 300
        waited = 0
        
        while waited < max_wait:
            try:
                status = client.beta.threads.runs.retrieve(
                    thread_id=thread.id,
                    run_id=run.id
                )
                
                if status.status == "completed":
                    break
                elif status.status in ["failed", "cancelled", "expired"]:
                    return None
                
                time.sleep(2)
                waited += 2
                
            except Exception:
                return None
        
        if waited >= max_wait:
            return None
        
        # Retrieve messages
        all_messages = client.beta.threads.messages.list(thread_id=thread.id).data
        assistant_msg = next((m for m in all_messages if m.role == "assistant"), None)
        
        if not assistant_msg or not assistant_msg.content:
            return None
        
        state["eapc_agent_output"] = assistant_msg.content[0].text.value
        
        print("\033[34m-------------------------------------->run_validation_mapping_tool completed\033[0m")
        print(state["eapc_agent_output"])
        return state
        
    except Exception:
        return None

    