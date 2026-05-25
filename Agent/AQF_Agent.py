# import os
# import time
# from openai import OpenAI
# from utils.State import OutputState
# from scr.prompts.prompt import aqf_agent_instruction, aqf_agent_prompt
# import json
# from dotenv import load_dotenv
# load_dotenv()

# def aqf_agent(state:OutputState)->OutputState:
#     print("-------------------------------------->aqf_agent started")
#     if not state:
#         return  None

#     vector_store_id=state.get("vector_store_id")

#     # Initialize OpenAI client
#     try:
#         api_key = os.getenv("OPENAI_API_KEY")
#         if not api_key:
#                 return None
#         client = OpenAI(api_key=api_key)
#     except Exception:
#         return None
    
#     try:
#         # Step 1: Try to use existing assistant
#         print("\033[33m-------------------------------------->Checking existing assistant...\033[0m")
#         assistant_id = "asst_fMKRMdTfzud6d5Zkm3rqplbp4"
#         try:
#             assistant = client.beta.assistants.retrieve(assistant_id=assistant_id)
#             print(f"\033[32mUsing existing assistant with ID: {assistant_id}\033[0m")
#         except Exception:
#             # If assistant doesn't exist or fails, create a new one
#             print(f"\033[31mFailed to retrieve assistant with ID {assistant_id}, creating a new assistant...\033[0m")
#             assistant = client.beta.assistants.create(
#                 name="Validation Mapping Tool - Assessment Validator(AQF_Agent)",
#                 instructions=aqf_agent_instruction(),
#                 model="gpt-4.1-2025-04-14",
#                 tools=[{"type": "file_search"}],
                
#             )
#             assistant_id = assistant.id
#         # Step 2: Create thread with user message
#         print("\033[33m-------------------------------------->Creating thread...\033[0m")
#         thread = client.beta.threads.create(
#         tool_resources={"file_search": {"vector_store_ids": [vector_store_id]}}
#         )
#         print("-------------------------------------->AQF thread created",thread)   
#         # # Send the message
#         prompt = aqf_agent_prompt()
#         client.beta.threads.messages.create(
#               thread_id=thread.id,
#               role="user",
#               content=prompt
#         )
          
#         # Step 3: Start the run with vector store override
#         print("\033[33m-------------------------------------->Starting run AQF...\033[0m")
#         run = client.beta.threads.runs.create(
#               thread_id=thread.id,
#               assistant_id=assistant_id,

#         )
#         # Step 4: Poll for completion
#         print("\033[33m-------------------------------------->Polling for completion AQF...\033[0m")
#          # 4️⃣ Poll until complete
#         while True:
#             time.sleep(2)
#             status = client.beta.threads.runs.retrieve(
#                 thread_id=thread.id, run_id=run.id
#             )
#             if status.status == "completed":
#                 break
#             if status.status in ("failed", "cancelled", "expired"):
#                 raise RuntimeError(f"Run failed: {status.status}")
#         # Step 5: Retrieve messages
#         all_messages = client.beta.threads.messages.list(thread_id=thread.id).data
#         assistant_msg = next((m for m in all_messages if m.role == "assistant"), None)
#         if not assistant_msg or not assistant_msg.content:
#             return None
#         state["aqf_agent_output"] = assistant_msg.content[0].text.value
#         # print(assistant_msg.content[0].text.value)
#         print("\033[34m-------------------------------------->AQF_AGENT completed\033[0m")
#         output = state["aqf_agent_output"]
#         extract_file_path = "TempData/aqf_agent_output.json"
#         # Step 6: Save the JSON output to file
#         try:
#             if output:
#                 if isinstance(output, dict):
#                     with open(extract_file_path, "w", encoding="utf-8") as f:
#                         json.dump(output, f, indent=4, ensure_ascii=False)
#                 elif isinstance(output, str):
#                     try:
#                         parsed_json = json.loads(output)
#                         with open(extract_file_path, "w", encoding="utf-8") as f:
#                             json.dump(parsed_json, f, indent=4, ensure_ascii=False)
#                         print("\033[32m-------------------------------------->json saved successfully\033[0m")
#                     except json.JSONDecodeError:
#                         txt_file_path = os.path.splitext(extract_file_path)[0] + ".txt"
#                         with open(txt_file_path, "w", encoding="utf-8") as f:
#                             f.write(output)
#                         print("\033[33mOutput saved as plain text due to JSON parsing error.\033[0m")
#             else:
#                 print("\033[31mUnsupported output type for saving\033[0m")
#         except Exception as e:
#             print(f"\033[31mError saving file: {str(e)}\033[0m")
#         return {"aqf_agent_output": output}
#     except Exception:
#         return None
# # Cross check if gaps mentioned are correct and also check question and activies which are mentioned correctly



# Json schema 
# {
#     "traffic_light_legend": {
#         "maps": {
#             "label": "Maps",
#             "color_hex": "#4CAF50"
#         },
#         "partially_maps": {
#             "label": "Partially Maps",
#             "color_hex": "#FFC107"
#         },
#         "does_not_map": {
#             "label": "Does not map",
#             "color_hex": "#F44336"
#         }
#     },
#     "notes": "This compliance validation report is based strictly on the evidence and artefacts provided in the merged analysis file (combined.json). All findings, status assignments, and recommendations are directly referenced from the supplied data. No assumptions or extrapolations have been made beyond the documented evidence.",
#     "overall_comments": {
#         "heading": "Overall Comments",
#         "major_risks_intro": "Major risks to non-compliance identified are as follows:",
#         "bullets": [
#             {
#                 "text": "Several performance criteria (e.g., 1.1, 1.3, 2.2, 3.2) lack any assessment instructions, marking guides, or assessment instruments. No contextualised or practical tasks are provided for these criteria, resulting in critical evidence gaps.",
#                 "status": "does_not_map"
#             },
#             {
#                 "text": "Performance checklists and templates are generic, not contextualised to the client’s industry or workplace, and do not provide separate rows or observable criteria for each performance criterion. This limits the validity and reliability of assessment.",
#                 "status": "partially_maps"
#             },
#             {
#                 "text": "Marking guides are present for some criteria but lack detail, do not specify observable behaviours, and are not tailored to each criterion or industry context.",
#                 "status": "partially_maps"
#             },
#             {
#                 "text": "Assessment instruments (e.g., checklists, templates) are not industry-standard, do not capture all required evidence (e.g., plural examples, state/territory legislation), and are not aligned to workplace or simulation pathways.",
#                 "status": "partially_maps"
#             },
#             {
#                 "text": "Plural noun rule is not met in multiple performance evidence requirements (e.g., only one example required where two or more are needed for sufficiency).",
#                 "status": "partially_maps"
#             },
#             {
#                 "text": "Some foundation skills (Numeracy, Digital Literacy) are only partially mapped, with no explicit assessment of calculation tasks or use of digital training aids/platforms.",
#                 "status": "partially_maps"
#             }
#         ]
#     },
#     "rectification_recommendations": [
#         "Add contextualised, practical assessment tasks and instructions for all unmapped performance criteria (e.g., 1.1, 1.3, 2.2, 3.2) in the Trainer Guide and supporting documents.",
#         "Revise all performance checklists to provide separate, criterion-specific rows and observable behaviours for each performance criterion. Contextualise checklists to the client’s industry and include workplace/simulation pathways.",
#         "Update marking guides to include detailed, criterion-specific observable behaviours and decision rules for each performance criterion, ensuring alignment with industry context.",
#         "Amend assessment instruments (e.g., checklists, templates) to require and record plural examples where required by the performance evidence (e.g., at least two modifications, two progress records, two feedback instances, two compliance applications).",
#         "Explicitly require and record both practical and theoretical components for each learner in relevant tasks and checklists.",
#         "Revise templates to align with current industry standards and provide pre-filled or sample examples for clarity.",
#         "Incorporate explicit tasks and questions to assess numeracy (e.g., calculation of time, distance, speed) and digital literacy (e.g., use of digital training aids, online platforms, digital record-keeping).",
#         "Ensure all assessment conditions are addressed in practical and knowledge tasks, including reasonable adjustment, authenticity, and sufficiency of evidence."
#     ],
#     "traffic_light_totals": {
#         "maps": 19,
#         "partially_maps": 22,
#         "does_not_map": 11,
#         "not_applicable": 0
#     }
# }