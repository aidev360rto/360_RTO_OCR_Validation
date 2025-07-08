import os
import time
from openai import OpenAI
from utils.State import OutputState
from scr.prompts.prompt import EAPC_Agent_Instruction, EAPC_Agent_prompt
import json
from dotenv import load_dotenv
load_dotenv()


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
            name="Validation Mapping Tool - Assessment Validator(EAPC_Agent)",     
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
        output=state["eapc_agent_output"]
        extract_file_path="TempData/eapc_agent_output.json"
         # Save the JSON output to file
        try:
            if output:
                if isinstance(output, dict):
                    # It's already a dict, save as JSON
                    with open(extract_file_path, "w", encoding="utf-8") as f:
                        json.dump(output, f, indent=4, ensure_ascii=False)

                elif isinstance(output, str):
                    try:
                        # Try to parse string to dict
                        parsed_json = json.loads(output)
                        with open(extract_file_path, "w", encoding="utf-8") as f:
                            json.dump(parsed_json, f, indent=4, ensure_ascii=False)
                        print("\033[32m-------------------------------------->json saved successfully\033[0m")    
                    except json.JSONDecodeError:
                        # If it's not a valid JSON string, save as plain text
                        txt_file_path = os.path.splitext(extract_file_path)[0] + ".txt"
                        with open(txt_file_path, "w", encoding="utf-8") as f:
                            f.write(output)
                        print("\033[33mOutput saved as plain text due to JSON parsing error.\033[0m")
            else:
                print("\033[31mUnsupported output type for saving\033[0m")
        except Exception as e:
            print(f"\033[31mError saving file: {str(e)}\033[0m")
        return state
        
    except Exception:
        return None

    