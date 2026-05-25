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

    # --- Rectification context ---
    is_rectification = state.get("is_rectification", False)
    prior_assessment = state.get("prior_assessment") or {}
    rectification_context = ""
    keep_items = []
    redo_items = []

    if is_rectification and prior_assessment and isinstance(prior_assessment, dict):
        prior_eapc = prior_assessment.get("validation_mapping", [])
        NOT_MAPPED = {"partially mapped", "not mapped", "does not map", "partially maps", "doesn't map"}
        
        for item in prior_eapc:
            pcs = item.get("performance_criteria", [])
            all_fully = all(
                pc.get("assessment_instructions", {}).get("status", "").lower() not in NOT_MAPPED
                and pc.get("marking_guide", {}).get("status", "").lower() not in NOT_MAPPED
                and pc.get("assessment_instrument", {}).get("status", "").lower() not in NOT_MAPPED
                and pc.get("assessment_instructions", {}).get("status", "").strip() != ""
                and pc.get("marking_guide", {}).get("status", "").strip() != ""
                and pc.get("assessment_instrument", {}).get("status", "").strip() != ""
                for pc in pcs
            ) if pcs else False
            
            if all_fully:
                keep_items.append(item)
            else:
                redo_items.append(item)
        
        if redo_items:
            rectification_context = f"""
=== RECTIFICATION MODE ===
You are re-evaluating specific elements that were previously assessed as Partially maps or Does not map.

Previously flagged elements:
{json.dumps(redo_items, indent=2)}

Instructions:
- Review the updated trainer guide provided by the user.
- For each flagged element, check whether the previously identified gaps have been addressed.
- Assign status honestly based on what the updated trainer guide actually contains:
  - 'Fully mapped' ONLY if the gap is completely resolved.
  - 'Partially maps' if the gap is only partially addressed.
  - 'Does not map' if no meaningful change was made.
- Do NOT upgrade status unless the evidence in the trainer guide clearly justifies it.
- Output ONLY the JSON for these re-evaluated elements.
"""
        elif keep_items:
            print("EAPC: All elements already fully mapped. Returning prior results.")
            return {"eapc_agent_output": json.dumps({"validation_mapping": keep_items})}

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
        # Inject rectification context
        if is_rectification and rectification_context:
            print("\033[36m-------------------------------------->Injecting Rectification Context (EAPC)...\033[0m")
            client.beta.threads.messages.create(
                thread_id=thread.id,
                role="user",
                content=rectification_context
            )
            client.beta.threads.messages.create(
                thread_id=thread.id,
                role="user",
                content="DIRECTIVE: Target the redo items specifically. Provide updated mapping JSON for these items ONLY."
            )

        # --- FIX: Scope cross-validation prompt based on mode ---
        cross_validation_prompt = """Re-validate ONLY the previously flagged elements provided above.
Do not evaluate or include any other elements or performance criteria.
Output only the final JSON for those flagged elements, with no explanations.""" if is_rectification else \
"""System Used: fully map, partially map, does not map
• Practical tasks are insufficient and not contextualised enough
o   Some instructions only partially map or do not map to the relevant PC, PE and FS requirements of the unit.
o   Performance Checklists were provided but they were not specific and provided with separate rows per criterion
o   Contextualisation must be done to align with the client's industry/objectives (simulation is an RTO offering different courses, no instructions for a workplace pathway, if applicable)
o   Templates are not industry-standard/not commonly used in the industry

Validation Notes to apply:
- Practical tasks are insufficient and not contextualised enough.  
- Some instructions only partially map or do not map to the relevant PC, PE, and FS requirements of the unit.  
- Performance checklists are provided but are not specific, and not broken down per criterion.  
- Contextualisation must align with the client's industry/objectives. Current simulation uses generic RTO contexts only, with no workplace pathway instructions where applicable.  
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

        # Send the message (scoped to redo if rectification)
        target_elements = redo_items if (is_rectification and redo_items) else element_text

        # --- FIX: Send ALL messages first, then create ONE run ---
        prompts = [
            EAPC_Agent_prompt(elements_text=target_elements, unit_text=unit_text, summary_report=summary_report, industry_context=industry_context),
            cross_validation_prompt
        ]
        for prompt in prompts:
            client.beta.threads.messages.create(
                thread_id=thread.id,
                role="user",
                content=prompt
            )

        # Step 3: Start a single run after all messages are sent
        print("\033[33m-------------------------------------->Starting run EAPC...\033[0m")
        run = client.beta.threads.runs.create(
            thread_id=thread.id,
            assistant_id=assistant_id,
            tool_choice={"type": "file_search"},
        )

        # Step 4: Poll for completion
        print("\033[33m-------------------------------------->Polling for completion EAPC...\033[0m")
        while True:
            time.sleep(2)
            status = client.beta.threads.runs.retrieve(
                thread_id=thread.id, run_id=run.id
            )
            if status.status == "completed":
                break
            if status.status in ("failed", "cancelled", "expired"):
                print(f"\033[31m-------------------------------------->Run EAPC FAILED: {status.status}\033[0m")
                if status.last_error:
                    print(f"\033[31mError Details: {status.last_error.message}\033[0m")
                raise RuntimeError(f"Run failed: {status.status}")
        # Step 5: Retrieve and Merge
        all_messages = client.beta.threads.messages.list(thread_id=thread.id).data
        assistant_msgs = [m for m in all_messages if m.role == "assistant"]
        if not assistant_msgs:
            print("\033[31m-------------------------------------->No assistant message found for EAPC!\033[0m")
            return {"eapc_agent_output": None}
            
        assistant_msg = assistant_msgs[0] # Newest first
        if not assistant_msg.content:
            print("\033[31m-------------------------------------->Assistant message has NO content for EAPC!\033[0m")
            return {"eapc_agent_output": None}

        raw_output = assistant_msg.content[0].text.value
        
        # Merge if necessary
        if is_rectification and keep_items:
            print("\033[36mEAPC: Merging Assistant output with keep_items...\033[0m")
            try:
                # Clean the response if it contains markdown code blocks
                if "```json" in raw_output:
                    raw_output = raw_output.split("```json")[1].split("```")[0].strip()
                elif "```" in raw_output:
                    raw_output = raw_output.split("```")[1].split("```")[0].strip()
                
                new_data = json.loads(raw_output)
                
                # Handle different possible response structures
                new_list = []
                if isinstance(new_data, dict):
                    if "validation_mapping" in new_data:
                        new_list = new_data["validation_mapping"]
                    elif "elements_and_performance_criteria" in new_data:
                        # Some versions of prompt might return this key
                        new_list = new_data["elements_and_performance_criteria"]
                elif isinstance(new_data, list):
                    new_list = new_data
                
                # Combine keep_items + new_list
                # Note: We should probably ensure no duplicates by element name, 
                # but keep_items and redo_items were partitioned by element.
                combined_list = keep_items + new_list
                
                final_obj = {"validation_mapping": combined_list}
                raw_output = json.dumps(final_obj, indent=2)
                print("\033[32mEAPC: Successfully merged. Total elements:", len(combined_list), "\033[0m")
            except Exception as e:
                print(f"\033[31mEAPC: Failed to merge: {e}. Returning raw output.\033[0m")

        state["eapc_agent_output"] = raw_output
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