import os
import time
from openai import OpenAI
from utils.State import OutputState
from scr.prompts.prompt import EAPC_Agent_Instruction, EAPC_Agent_prompt
import json
from dotenv import load_dotenv
load_dotenv()
def eapc_agent(state: OutputState) -> OutputState:
    print("-------------------------------------->run_validation_mapping_tool started")
    if not state:
        return None
    vector_store_id = state.get("vector_store_id")
    element_text = state.get("extracted_uoc_json_output")
    parsed_json = element_text
    element_text = parsed_json["elements_and_performance_criteria"]
    unit_text = parsed_json["unit"]
    summary_report=state.get("summary_report")
    industry_context=state.get("industry_context")
    try:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            return None
        client = OpenAI(api_key=api_key)
    except Exception:
        return None
    try:
        # Step 1: Try to use existing assistant
        print("\033[33m-------------------------------------->Checking existing assistant...\033[0m")
        # assistant_id = "asst_SbApoCri5NY1jj0r0rLDIzmj"  Best working till now 12-08-2025 23:04 PM
        # assistant_id = "asst_uR6cGkK5QB0iC6PCnNCZIQvj" Best Worked till Now 14-08-2025 15:07 PM
        # assistant_id = "asst_FCzaW7LV6XHYwZtbKFU4FIMV" Best Worked till Now 18-08-2025 16:14 PM
        # assistant_id = "asst_fHpLaRONgoFkk8qnzLw0v7FF" Best Worked till Now 12-12-2025 12:07 PM
        assistant_id = "asst_2MZsurfwZVhi0KyNRL6MpZe5"
        try:
            assistant = client.beta.assistants.retrieve(assistant_id=assistant_id)
            print(f"\033[32mUsing existing assistant with ID: {assistant_id}\033[0m")
        except Exception:
            # If assistant doesn't exist or fails, create a new one
            print(f"\033[31mFailed to retrieve assistant with ID {assistant_id}, creating a new assistant...\033[0m")
            assistant = client.beta.assistants.create(
                name="Validation Mapping Tool - Assessment Validator(EAPC_Agent)",
                instructions=EAPC_Agent_Instruction(),
                model="gpt-4.1-2025-04-14",
                tools=[{"type": "file_search"}],
                
            )
            assistant_id = assistant.id
        # Step 2: Create thread with user message
        print("\033[33m-------------------------------------->Creating thread...\033[0m")
        thread = client.beta.threads.create(
            tool_resources={"file_search": {"vector_store_ids": [vector_store_id]}}
        )
        print("-------------------------------------->EAPC thread created",thread)
        # # Send the message
        for prompt in [
    EAPC_Agent_prompt(elements_text=element_text, unit_text=unit_text,summary_report=summary_report,industry_context=industry_context),
    """System Used:fully map,partilly map,does not map
•   Practical tasks are insufficient and not contextualised enough
o   Some instructions only partially map or do not map to the relevant PC, PE and FS requirements of the unit.
o   Performance Checklists were provided but they were not specific and provided with separate rows per criterion
o   Contextualisation must be done to align with the client’s industry/objectives (simulation is an RTO offering different courses, no instructions for a workplace pathway, if applicable)
o   Templates are not industry-standard/not commonly used in the industry

Validation Notes to apply:
- Practical tasks are insufficient and not contextualised enough.  
- Some instructions only partially map or do not map to the relevant PC, PE, and FS requirements of the unit.  
- Performance checklists are provided but are not specific, and not broken down per criterion.  
- Contextualisation must align with the client’s industry/objectives. Current simulation uses generic RTO contexts only, with no workplace pathway instructions where applicable.  
- Templates are not industry-standard and are not commonly used in the relevant industry.  

STRICT VALIDATION LAYER:
- Verify that the output is a VALID and COMPLETE JSON object.  
- The JSON must include a mapping for EVERY Element and EVERY Performance Criterion listed in the unit.  
- The JSON must explicitly reference all relevant Knowledge Questions and Practical Activities that align with each Performance Criterion.  
- If no relevant Knowledge Question or Activity exists, this must be noted under "gaps".  
- If any Element or Performance Criterion is missing, the output is INVALID.  
- If output is incomplete, immediately regenerate the full JSON and include ALL missing elements/criteria until the report is complete.  
- Do not output explanations, summaries, or placeholders like "repeat for other elements".  
- Only output the final complete JSON object.  

"""
]:

          client.beta.threads.messages.create(
              thread_id=thread.id,
              role="user",
              content=prompt
          )
          
          # Step 3: Start the run with vector store override
          print("\033[33m-------------------------------------->Starting run EAPC...\033[0m")
          run = client.beta.threads.runs.create(
              thread_id=thread.id,
              assistant_id=assistant_id,
              tool_choice={"type": "file_search"},
          )
          # Step 4: Poll for completion
          print("\033[33m-------------------------------------->Polling for completion EAPC...\033[0m")
           # 4️⃣ Poll until complete
          while True:
            time.sleep(2)
            status = client.beta.threads.runs.retrieve(
                thread_id=thread.id, run_id=run.id
            )
            if status.status == "completed":
                break
            if status.status in ("failed", "cancelled", "expired"):
                raise RuntimeError(f"Run failed: {status.status}")
        # Step 5: Retrieve messages
        all_messages = client.beta.threads.messages.list(thread_id=thread.id).data
        assistant_msg = next((m for m in all_messages if m.role == "assistant"), None)
        if not assistant_msg or not assistant_msg.content:
            return None
        state["eapc_agent_output"] = assistant_msg.content[0].text.value
        # print(assistant_msg.content[0].text.value)
        print("\033[34m-------------------------------------->run_validation_mapping_tool completed\033[0m")
        output = state["eapc_agent_output"]
        extract_file_path = "TempData/eapc_agent_output.json"
        # Step 6: Save the JSON output to file
        try:
            if output:
                if isinstance(output, dict):
                    with open(extract_file_path, "w", encoding="utf-8") as f:
                        json.dump(output, f, indent=4, ensure_ascii=False)
                elif isinstance(output, str):
                    try:
                        parsed_json = json.loads(output)
                        with open(extract_file_path, "w", encoding="utf-8") as f:
                            json.dump(parsed_json, f, indent=4, ensure_ascii=False)
                        print("\033[32m-------------------------------------->json saved successfully\033[0m")
                    except json.JSONDecodeError:
                        txt_file_path = os.path.splitext(extract_file_path)[0] + ".txt"
                        with open(txt_file_path, "w", encoding="utf-8") as f:
                            f.write(output)
                        print("\033[33mOutput saved as plain text due to JSON parsing error.\033[0m")
            else:
                print("\033[31mUnsupported output type for saving\033[0m")
        except Exception as e:
            print(f"\033[31mError saving file: {str(e)}\033[0m")
        return {"eapc_agent_output": output}
    except Exception:
        return None
# Cross check if gaps mentioned are correct and also check question and activies which are mentioned correctly