import os
import time
from openai import OpenAI
from utils.State import OutputState
from scr.prompts.prompt import pe_agent_instruction,pe_agent_prompt
import json
import logging
from dotenv import load_dotenv
load_dotenv()


def pe_agent(state:OutputState)->OutputState:
    print("-------------------------------------->pe_agent started")
    if not state:
        return  None

    vector_store_id=state.get("vector_store_id")
    summary_report=state.get("summary_report")
    industry_context=state.get("industry_context")
    element_text=state.get("extracted_uoc_json_output")
    # print("-------------------------------------->pe_agent element_text",element_text)
    parsed_json = element_text
    element_text=parsed_json["performance_evidence"]
    unit_text=parsed_json["unit"]
    # print("-------------------------------------->pe_agent element_text",element_text)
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
        # assistant_id = "asst_Vd8oNY9ABAfFyBrZDwR5e9eO1"
        # assistant_id = "asst_DKOm7W1COgO9quTpN0UwcYT2" Last used 12-08 18:12
        # assistant_id = "asst_dadyOD2SD7xl4UWAUtCbA3CG"
        # assistant_id = "asst_hiDX0QsVkO4tjnetXmZiOsG3" Last used 25-11-2025 Best working
        # assistant_id = "asst_Vl7BNLUwFSzVfsBdLOll7SKv" Last used 27-11 at 15:39
        # assistant_id = "asst_Eh5PoOclr0A366iqu7lmJuoZ" Last Used 28-11 at 11:30
        assistant_id = "asst_WsAIsSZAn9ZZdsNFOKqocwnt"
        try:
            assistant = client.beta.assistants.retrieve(assistant_id=assistant_id)
            print(f"\033[32mUsing existing assistant with ID: {assistant_id}\033[0m")
        except Exception:
            # If assistant doesn't exist or fails, create a new one
            print(f"\033[31mFailed to retrieve assistant with ID {assistant_id}, creating a new assistant...\033[0m")
            assistant = client.beta.assistants.create(
                name="Validation Mapping Tool - Assessment Validator(PE_Agent)",
                instructions=pe_agent_instruction(),
                model="gpt-4.1-2025-04-14",
                tools=[{"type": "file_search"}],
                
            )
            assistant_id = assistant.id
        # Step 2: Create thread with user message
        print("\033[33m-------------------------------------->Creating thread...\033[0m")
        thread = client.beta.threads.create(
            tool_resources={"file_search": {"vector_store_ids": [vector_store_id]}}
        )
        print("-------------------------------------->PE thread created",thread)
        # # Send the message
        for prompt in [pe_agent_prompt(elements_text=element_text,unit_text=unit_text,summary_report=summary_report,industry_context=industry_context), 
 """You are performing a **cross-validation** of the output from the PE agent.

Tasks:
1. **Verify Gaps** – Check if every gap mentioned in the previous output is factually correct.
2. **Verify Questions & Activities** – Ensure that all questions and activities listed are correctly matched to their relevant performance evidence.
3. **If Missing** – If the report has no questions or activities for a criterion, use the **file search tool** to locate relevant questions and activities from the Trainer Guide and include them in the output.
4. **Strict Output Format** – Output must be in the **existing JSON schema** exactly as before.
5. **Formatting Rules** – Do **not** include any citation markers like [1], (1), etc. in the output.
6. **No Invented Content** – Only use data from the provided input or file search results.
7. **Validate Every Point** – Create validation for **every single point of the UOC**, ensuring that no point is left unvalidated.
8. **Return Only JSON** – The output must be only the final validated JSON, with no explanations.
9. **Mapping Verification & Correction (MANDATORY)**
   - For every item, verify the mapping between questions/activities and the correct performance evidence criterion.
   - **If any mapping is incorrect, update it to the correct criterion using the most relevant context from the UOC PE or the Trainer Guide (via the file search tool).**
   - Do not merely flag errors; **always provide the corrected mapping**.
   - Use exact criterion IDs/titles from the UOC PE where applicable, supported by file search results for accuracy.

10. **ADDITIONAL COMPLETION RULES (MOST MANDATORY)**
   - Do NOT output placeholders such as "continue for every item", "etc.", or comments like `// ...`.
   - Do NOT summarise or instruct. Output must contain a fully expanded JSON covering **all performance evidence items**.
   - If you cannot fit all items in one pass, you must continue generating until every requirement is included.
   - The output is INVALID unless every performance evidence point from the unit is mapped in JSON.
   - The final answer must always be a **single complete JSON object**.
"""]:
          client.beta.threads.messages.create(
              thread_id=thread.id,
              role="user",
              content=prompt
          )
          
          # Step 3: Start the run with vector store override
          print("\033[33m-------------------------------------->Starting run PE...\033[0m")
          run = client.beta.threads.runs.create(
              thread_id=thread.id,
              assistant_id=assistant_id,
              tool_choice={"type": "file_search"},

          )
          # Step 4: Poll for completion
          print("\033[33m-------------------------------------->Polling for completion PE...\033[0m")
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
        state["pe_agent_output"] = assistant_msg.content[0].text.value
        # print(assistant_msg.content[0].text.value)
        print("\033[34m-------------------------------------->PE_AGENT completed\033[0m")
        output = state["pe_agent_output"]
        extract_file_path = "TempData/pe_agent_output.json"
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
        return {"pe_agent_output": output}
    except Exception:
        return None
# Cross check if gaps mentioned are correct and also check question and activies which are mentioned correctly