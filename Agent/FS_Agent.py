import os
import time
from openai import OpenAI
from utils.State import OutputState
from scr.prompts.prompt import fs_agent_instruction,fs_agent_prompt
import json
from dotenv import load_dotenv
load_dotenv()


def fs_agent(state:OutputState)->OutputState:
    print("-------------------------------------->fs_agent started")
    if not state:
        return  None

    vector_store_id=state.get("vector_store_id")
    element_text=state.get("extracted_uoc_json_output")
    summary_report=state.get("summary_report")
    industry_context=state.get("industry_context")
    parsed_json = element_text
    element_text=parsed_json["foundation_skills"]
    unit_text=parsed_json["unit"]

    # --- Rectification context ---
    is_rectification = state.get("is_rectification", False)
    prior_assessment = state.get("prior_assessment") or {}
    rectification_context = ""
    keep_items = []
    redo_items = []

    if is_rectification and prior_assessment and isinstance(prior_assessment, dict):
        prior_fs = prior_assessment.get("foundation_skills_mapping", [])
        NOT_MAPPED_STATUSES = {"partially mapped", "not mapped", "does not map", "partially maps", "doesn't map"}

        keep_items = [i for i in prior_fs if i.get("mapping_status", "").lower() not in NOT_MAPPED_STATUSES]
        redo_items = [i for i in prior_fs if i.get("mapping_status", "").lower() in NOT_MAPPED_STATUSES]
        
        if redo_items:
            rectification_context = f"""
=== RECTIFICATION MODE ===
You are re-evaluating specific Foundation Skills that were previously assessed as partially mapped or not mapped.

Previously flagged items:
{json.dumps(redo_items, indent=2)}

Instructions:
- Review the updated trainer guide provided by the user.
- For each flagged item, check whether the previously identified gaps have been addressed.
- Assign status honestly based on what the updated trainer guide actually contains:
  - 'Fully mapped' ONLY if the gap is completely resolved.
  - 'Partially mapped' if the gap is only partially addressed.
  - 'Not mapped' if no meaningful change was made.
- Do NOT upgrade status unless the evidence in the trainer guide clearly justifies it.
- Output ONLY the JSON for these re-evaluated items.
"""
        elif keep_items:
            print("FS: All items already fully mapped. Returning prior results.")
            return {"fs_agent_output": json.dumps({"foundation_skills_mapping": keep_items})}

    # print("-------------------------------------->fs_agent element_text",element_text)
    # Initialize OpenAI client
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
        assistant_id = "asst_n2w2bU7BBlEj5FtAk3TcMrRC"
        try:
            assistant = client.beta.assistants.retrieve(assistant_id=assistant_id)
            print(f"\033[32mUsing existing assistant with ID: {assistant_id}\033[0m")
        except Exception:
            # If assistant doesn't exist or fails, create a new one
            print(f"\033[31mFailed to retrieve assistant with ID {assistant_id}, creating a new assistant...\033[0m")
            assistant = client.beta.assistants.create(
                name="Validation Mapping Tool - Assessment Validator(FS_Agent)",
                instructions=fs_agent_instruction(),
                model="gpt-4.1-2025-04-14",
                tools=[{"type": "file_search"}],
                
            )
            assistant_id = assistant.id
        print("\033[33m-------------------------------------->Creating thread...\033[0m")
        thread = client.beta.threads.create(
            tool_resources={"file_search": {"vector_store_ids": [vector_store_id]}}
        )
        print("-------------------------------------->FS thread created", thread)

        # Inject rectification context
        if is_rectification and rectification_context:
            print("\033[36m-------------------------------------->Injecting Rectification Context (FS)...\033[0m")
            client.beta.threads.messages.create(
                thread_id=thread.id,
                role="user",
                content=rectification_context
            )
            client.beta.threads.messages.create(
                thread_id=thread.id,
                role="user",
                content="DIRECTIVE: Target ONLY the redo items. Provide updated JSON for these items."
            )

        # --- FIX: Scope cross-validation prompt based on mode ---
        cross_validation_prompt = """Re-validate ONLY the previously flagged Foundation Skills provided above.
Do not evaluate or include any other foundation skills.
Output only the final JSON for those flagged items, with no explanations.""" if is_rectification else \
"Cross check if gaps mentioned are correct and also check question and activities which are mentioned correctly and Don't include citation markers in output and provide me output in existing json format"

        # Send the message (scoped to redo if rectification)
        target_fs = redo_items if (is_rectification and redo_items) else element_text

        # --- FIX: Send ALL messages first, then create ONE run ---
        prompts = [
            fs_agent_prompt(elements_text=target_fs, unit_text=unit_text, summary_report=summary_report, industry_context=industry_context),
            cross_validation_prompt
        ]
        for prompt in prompts:
            client.beta.threads.messages.create(
                thread_id=thread.id,
                role="user",
                content=prompt
            )

        # Step 3: Start a single run after all messages are sent
        print("\033[33m-------------------------------------->Starting run FS...\033[0m")
        run = client.beta.threads.runs.create(
            thread_id=thread.id,
            assistant_id=assistant_id,
        )

        # Step 4: Poll for completion
        print("\033[33m-------------------------------------->Polling for completion FS...\033[0m")
        while True:
            time.sleep(2)
            status = client.beta.threads.runs.retrieve(
                thread_id=thread.id, run_id=run.id
            )
            if status.status == "completed":
                break
            if status.status in ("failed", "cancelled", "expired"):
                print(f"\033[31m-------------------------------------->Run FS FAILED: {status.status}\033[0m")
                if status.last_error:
                    print(f"\033[31mError Details: {status.last_error.message}\033[0m")
                raise RuntimeError(f"Run failed: {status.status}")
        # Step 5: Retrieve and Merge
        all_messages = client.beta.threads.messages.list(thread_id=thread.id).data
        assistant_msgs = [m for m in all_messages if m.role == "assistant"]
        if not assistant_msgs:
            print("\033[31m-------------------------------------->No assistant message found for FS!\033[0m")
            return {"fs_agent_output": None}

        assistant_msg = assistant_msgs[0]  # Newest first
        if not assistant_msg.content:
            print("\033[31m-------------------------------------->Assistant message has NO content for FS!\033[0m")
            return {"fs_agent_output": None}

        raw_output = assistant_msg.content[0].text.value

        # Python-side merge for rectification
        if is_rectification and keep_items:
            print("\033[36mFS: Merging assistant response with keep_items...\033[0m")
            try:
                if "```json" in raw_output:
                    raw_output = raw_output.split("```json")[1].split("```")[0].strip()
                elif "```" in raw_output:
                    raw_output = raw_output.split("```")[1].split("```")[0].strip()
                
                new_data = json.loads(raw_output)
                new_list = []
                if isinstance(new_data, dict):
                    if "foundation_skills_mapping" in new_data:
                        new_list = new_data["foundation_skills_mapping"]
                elif isinstance(new_data, list):
                    new_list = new_data
                    
                combined = keep_items + new_list
                raw_output = json.dumps({"foundation_skills_mapping": combined}, indent=2)
                print("\033[32mFS: Merged successfully. Count:", len(combined), "\033[0m")
            except Exception as e:
                print(f"\033[31mFS: Merge failed: {e}. Returning raw.\033[0m")

        state["fs_agent_output"] = raw_output
        print("\033[34m-------------------------------------->FS_AGENT completed\033[0m")
        output = state["fs_agent_output"]
        extract_file_path = "TempData/fs_agent_output.json"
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
        return {"fs_agent_output": output}
    except Exception:
        return None
# Cross check if gaps mentioned are correct and also check question and activies which are mentioned correctly    