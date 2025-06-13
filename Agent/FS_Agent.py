# import os
# import re
# import sys
# import time
# import json
# from openai import OpenAI

# client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

# # Load the foundation skills JSON input
# def load_foundation_skills_data(file_path="D:/ATVValidationTool2/ATV5/TempData/uoc_extraction_resultx.json"):
#     """Load the foundation skills from JSON file"""
#     try:
#         with open(file_path, "r", encoding="utf-8") as f:
#             data = json.load(f)
#         return data
#     except FileNotFoundError:
#         print(f"❌ ERROR: Input file '{file_path}' not found.")
#         print("Please ensure the foundation skills JSON file exists.")
#         sys.exit(1)
#     except json.JSONDecodeError as e:
#         print(f"❌ ERROR: Invalid JSON in input file '{file_path}': {e}")
#         sys.exit(1)

# # Load the input data
# input_data = load_foundation_skills_data()

# # Validate input structure
# if "foundation_skills" not in input_data:
#     print("❌ ERROR: Input JSON must contain 'foundation_skills' key")
#     sys.exit(1)

# foundation_skills_data = input_data["foundation_skills"]
# print(f"📋 Loaded {len(foundation_skills_data)} foundation skills for validation mapping")

# # Create formatted string of foundation skills for the prompt
# skills_text = ""
# for i, skill in enumerate(foundation_skills_data, 1):
#     skills_text += f"\n{i}.0 {skill['skill']}\n"
#     skills_text += f"Description: {skill['description']}\n"

# assistant = client.beta.assistants.create(
#         name="Foundation Skills Validation Mapping Tool",
#         instructions="""
# You are an expert training auditor creating a Foundation Skills Validation Mapping Tool analysis for competency-based education.

# You will be provided with a list of Foundation Skills and their descriptions.

# Your task is to create a comprehensive validation mapping analysis for each Foundation Skill, analyzing how well assessment activities demonstrate these foundational competencies.

# Return your findings as a valid JSON object with this exact structure (3 columns only):

# {
#     "foundation_skills_validation": [
#         {
#             "foundation_skill": "1.0 Writing",
#             "description": "Develops texts dealing with complex ideas and concepts using specialised and detailed language to convey explicit information regarding personal development",
#             "assessment_activities_demonstrating_foundation_skills": "Partially maps\nActivity 1 analyse personal development needs\nActivity 2 develop on self-regulation management plan\nActivity 3 adjust self-regulation plan\nActivity 4 implement and monitor personnel skills\nActivity 5 refining personal development\n\nWork outputs must be more relevant to conveying explicit information regarding personal development – some activities are too vague or do not require the student to check own personal development.\n\nGap\nActivity 4 implement and monitor personnel skills\nActivity 5 refining personal development\n\nNo specific instructions were provided to identify the following implications in carrying out own role:\n• behaviour\n• language\n• other organisational responsibilities"
#         }
#     ]
# }

# For each Foundation Skill, create a single comprehensive assessment activities column that includes:

# 1. STATUS - Start with "Fully maps", "Partially maps", or "Does not map"
# 2. ACTIVITIES LIST - List relevant assessment activities
# 3. GAPS ANALYSIS - Identify specific gaps (marked with "Gap" label)  
# 4. RECOMMENDATIONS - Provide specific improvement suggestions with bullet points

# Format everything as a single text block for the third column, using line breaks and formatting as shown in the example.

# Use realistic assessment validation scenarios typical in VET training:
# - Consider how foundation skills are typically demonstrated through assessment activities
# - Identify common gaps in foundation skills coverage
# - Provide constructive recommendations for better skill demonstration
# - Use appropriate mapping statuses based on typical coverage levels
# - Focus on practical application of foundation skills in workplace contexts

# Foundation skills should be demonstrated through:
# - Writing: Complex texts, reports, plans, documentation
# - Enterprise and initiative: Problem-solving, decision-making, innovation
# - Planning and organising: Strategic planning, resource management, coordination
# - Numeracy: Data analysis, calculations, measurements
# - Oral communication: Presentations, discussions, consultations
# - Navigate world of work: Professional relationships, workplace culture
# - Interact with others: Teamwork, collaboration, conflict resolution
# - Get work done: Task completion, productivity, efficiency

# Respond only with valid JSON. No prose, no markdown, no explanations.
# """,
#         model="gpt-4o",
#         tools=[{"type": "file_search"}],
#         tool_resources={
#             "file_search": {
#                 "vector_store_ids": ["vs_6842c839fd24819196a37fc729f23a56"]
#             }
#         }
#     )

# prompt_content = f'''
# Create a comprehensive Foundation Skills Validation Mapping Tool analysis for the following Foundation Skills:

# {skills_text}

# For each Foundation Skill listed above, create a detailed validation mapping analysis that examines:

# 1. ASSESSMENT ACTIVITIES - Analyze which assessment activities effectively demonstrate the foundation skill
# 2. STATUS - Determine if activities "Fully maps", "Partially maps", or "Does not map" to the skill
# 3. GAPS - Identify specific areas where current activities don't adequately address the foundation skill
# 4. RECOMMENDATIONS - Provide specific suggestions for improvement

# Return JSON with this structure:
# {{
#     "foundation_skills_validation": [
#         {{
#             "skill": "[Skill name]",
#             "description": "[Full skill description]",
#             "assessment_activities": {{
#                 "status": "Fully maps/Partially maps/Does not map",
#                 "activities": ["Activity 1 description", "Activity 2 description", "..."],
#                 "gaps": "Specific gaps identified in current assessment activities",
#                 "recommendations": "Specific recommendations for improvement"
#             }}
#         }}
#     ]
# }}

# Base your analysis on typical VET assessment activities such as:
# - Written reports and documentation
# - Practical demonstrations
# - Case studies and scenarios
# - Portfolio development
# - Workplace projects
# - Presentations and discussions

# Focus on how well these activities demonstrate the foundational competencies required in workplace contexts.

# Only output valid JSON.
# '''

# thread = client.beta.threads.create(
#         messages=[
#             {   
#                 "role": "user",
#                 "content": prompt_content
#             }
#         ]
#     )

# run = client.beta.threads.runs.create(
#         thread_id=thread.id,
#         assistant_id=assistant.id
#     )

# print("⏳ Creating Foundation Skills Validation Mapping analysis...")
# poll_interval = 2
# max_wait = 300
# waited = 0

# while True:
#     status = client.beta.threads.runs.retrieve(
#             thread_id=thread.id,
#             run_id=run.id
#         )
#     if status.status == "completed":
#         break
#     if status.status in ["failed", "cancelled", "expired"]:
#         sys.exit(f"ERROR: Run ended with status '{status.status}'")
#     if waited >= max_wait:
#         sys.exit("ERROR: Timed out waiting for the assistant to finish (5 minutes).")

#     time.sleep(poll_interval)
#     waited += poll_interval

# print("✅ Foundation Skills Validation Mapping analysis completed.")

# all_messages = client.beta.threads.messages.list(thread_id=thread.id).data
# assistant_msg = next((m for m in all_messages if m.role == "assistant"), None)
# if not assistant_msg:
#     sys.exit("ERROR: No assistant response found in the thread.")

# text_block = assistant_msg.content[0].text
# output_text = text_block.value

# # Save raw output for debugging
# raw_path = "foundation_skills_validation_RAW.txt"
# with open(raw_path, "w", encoding="utf-8") as f:
#     f.write(output_text)
# print(f"📝 Raw assistant response saved to '{raw_path}'")

# # Attempt to extract JSON block if it is embedded
# match = re.search(r'(\{\s*"foundation_skills_validation".*?\})', output_text, re.DOTALL)
# extracted_json = match.group(1) if match else output_text

# output_json_path = "foundation_skills_validation_mapping.json"
# try:
#     parsed = json.loads(extracted_json)
    
#     # Validate the structure
#     if "foundation_skills_validation" not in parsed:
#         raise ValueError("Missing 'foundation_skills_validation' key in response")
    
#     with open(output_json_path, "w", encoding="utf-8") as f:
#         json.dump(parsed, f, indent=2, ensure_ascii=False)
    
#     print(f"✅ Foundation Skills Validation Mapping report saved to '{output_json_path}'")
    
#     # Print detailed summary
#     skills_count = len(parsed["foundation_skills_validation"])
    
#     # Count mapping statuses
#     status_counts = {"Fully maps": 0, "Partially maps": 0, "Does not map": 0}
    
#     for skill in parsed["foundation_skills_validation"]:
#         activities_text = skill.get("assessment_activities_demonstrating_foundation_skills", "")
#         if activities_text.startswith("Fully maps"):
#             status_counts["Fully maps"] += 1
#         elif activities_text.startswith("Partially maps"):
#             status_counts["Partially maps"] += 1
#         elif activities_text.startswith("Does not map"):
#             status_counts["Does not map"] += 1
    
#     print(f"\n📊 FOUNDATION SKILLS VALIDATION SUMMARY:")
#     print(f"   Foundation Skills analyzed: {skills_count}")
    
#     print(f"\n📋 MAPPING STATUS:")
#     print(f"   Fully maps: {status_counts['Fully maps']}")
#     print(f"   Partially maps: {status_counts['Partially maps']}")
#     print(f"   Does not map: {status_counts['Does not map']}")
    
#     # Calculate overall coverage
#     if skills_count > 0:
#         coverage_percentage = ((status_counts['Fully maps'] + status_counts['Partially maps']) / skills_count) * 100
#         print(f"\n🎯 Overall Coverage: {coverage_percentage:.1f}%")
    
#     # Show skills with gaps
#     skills_with_gaps = []
#     for skill in parsed["foundation_skills_validation"]:
#         activities_text = skill.get("assessment_activities_demonstrating_foundation_skills", "")
#         if activities_text.startswith("Partially maps") or activities_text.startswith("Does not map"):
#             skills_with_gaps.append(skill["foundation_skill"])
    
#     if skills_with_gaps:
#         print(f"\n⚠️ Skills requiring attention: {', '.join(skills_with_gaps)}")
    
# except json.JSONDecodeError as e:
#     print("❌ ERROR: Could not extract valid JSON.")
#     print(f"➡️ Saved raw assistant response to '{raw_path}'")
#     print(f"➡️ JSON Error: {e}")
#     sys.exit(1)

# except ValueError as e:
#     print(f"❌ ERROR: Invalid JSON structure - {e}")
#     print(f"➡️ Saved raw assistant response to '{raw_path}'")
#     sys.exit(1)

# except Exception as e:
#     print(f"❌ An unexpected error occurred: {e}")
#     sys.exit(1)

# # Cleanup - delete the assistant after use
# try:
#     client.beta.assistants.delete(assistant.id)
#     print(f"🧹 Assistant {assistant.id} cleaned up successfully")
# except Exception as e:
#     print(f"⚠️ Warning: Could not delete assistant - {e}")

# print(f"\n✅ Foundation Skills Validation Mapping analysis completed successfully!")
# print(f"📥 Input file: foundation_skills_input.json")
# print(f"📄 Output file: {output_json_path}")
# print(f"🔍 Raw output: {raw_path}")

# FS_Agent.py (chat completions version)

import os
import json
import time
from typing import TypedDict, Optional
from openai import OpenAI

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

class State(TypedDict):
    input_path: str
    output_path: str
    foundation_skills_data: list
    prompt_content: str
    raw_output: Optional[str]
    parsed_output: Optional[dict]

def build_prompt(foundation_skills_data: list) -> str:
    prompt = """
You are an expert training auditor.

Your task is to validate how well each **Foundation Skill** is demonstrated in the provided assessment activities.

For each Foundation Skill:
- Analyze its description.
- Evaluate the mapping between the Foundation Skill and each assessment activity.
- Decide whether it "Fully maps", "Partially maps", or "Does not map".
- Suggest improvements if applicable.

Return your response strictly in the following JSON format:

{
  "foundation_skills_validation": [
    {
      "skill": "1.0 Writing",
      "description": "Develops texts dealing with complex ideas...",
      "assessment_activities": {
        "status": "Fully maps",
        "activities": [
          "Activity 1: Analyse personal development needs",
          "Activity 2: Draft and review development plan"
        ],
        "improvement_suggestions": "Clarify how the activity evaluates writing complexity."
      }
    }
  ]
}

Here is the data to validate:
"""
    for skill in foundation_skills_data:
        prompt += f"""
Skill: {skill['skill']}
Description: {skill['description']}
Assessment Activities:
{', '.join(skill.get('assessment_activities', []))}
"""
    return prompt.strip()

def load_foundation_skills_data(file_path: str) -> dict:
    with open(file_path, "r", encoding="utf-8") as f:
        return json.load(f)

def validate_input_structure(data: dict) -> list:
    if "foundation_skills" not in data:
        raise ValueError("Input JSON must contain 'foundation_skills' key")
    return data["foundation_skills"]

def run_openai_analysis(prompt_content: str) -> tuple[dict, str]:
    completion = client.chat.completions.create(
        model="gpt-4o",
        messages=[
            {
                "role": "system",
                "content": "You are an expert training auditor. Return only valid JSON. No prose, no markdown."
            },
            {
                "role": "user",
                "content": prompt_content
            }
        ],
        temperature=0.3,
    )

    output_text = completion.choices[0].message.content.strip()

    # Save raw response for debugging
    with open("debug_extracted.json", "w", encoding="utf-8") as dbg:
        dbg.write(output_text)

    try:
        cleaned = output_text.strip().removeprefix("```json").removesuffix("```").strip()
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as e:
        raise ValueError(f"JSON Decode Error: {e}. See debug_extracted.json for raw output.")

    if "foundation_skills_validation" not in parsed:
        raise ValueError("Missing 'foundation_skills_validation' key in parsed output")

    return parsed, output_text

def save_output(parsed: dict, output_path: str):
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(parsed, f, indent=2, ensure_ascii=False)

def main(state: State) -> State:
    data = load_foundation_skills_data(state["input_path"])
    state["foundation_skills_data"] = validate_input_structure(data)
    state["prompt_content"] = build_prompt(state["foundation_skills_data"])

    parsed, raw_output = run_openai_analysis(state["prompt_content"])
    state["parsed_output"] = parsed
    state["raw_output"] = raw_output

    save_output(parsed, state["output_path"])
    return state

if __name__ == "__main__":
    initial_state: State = {
        "input_path": "D:/ATVValidationTool2/ATV5/TempData/uoc_extraction_result.json",
        "output_path": "foundation_skills_validation_mapping.json",
        "foundation_skills_data": [],
        "prompt_content": "",
        "raw_output": None,
        "parsed_output": None
    }
    main(initial_state)
