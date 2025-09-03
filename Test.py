import os
import json
from openai import OpenAI
from dotenv import load_dotenv

load_dotenv()

def compliance_validator_agent(combined_file_path: str, output_file_path: str = "TempData/compliance_validator_output.json"):
    print("--------------------------------------> Compliance Validator Agent started")

    # Load JSON input
    try:
        with open(combined_file_path, "r", encoding="utf-8") as f:
            combined_json = json.load(f)
        print(f"\033[34mLoaded input JSON from {combined_file_path}\033[0m")
    except Exception as e:
        print(f"\033[31mError loading input JSON: {str(e)}\033[0m")
        return None

    # Initialize OpenAI client
    try:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            print("\033[31mNo API key found in environment\033[0m")
            return None
        client = OpenAI(api_key=api_key)
        print("\033[34mOpenAI client initialized successfully\033[0m")
    except Exception as e:
        print(f"\033[31mFailed to initialize OpenAI client: {str(e)}\033[0m")
        return None

    # Build schema instructions in the prompt
    schema_instructions = """
You are a VET Compliance Validator that outputs ONLY JSON matching the provided schema. Do not include markdown or explanations.

User Instruction:
You are given a merged analysis file (combined.json) containing the unit metadata and validation artefacts (PC, KE, PE, AC, tools, mapping notes).
Read it carefully and produce a Traffic-Light Compliance Validator Report in the EXACT JSON structure below.
Return a SINGLE JSON object, UTF-8, no extra text.

Instructions:

Build overall_comments and overall_findings bullets from recurring issues and risks in combined.json (e.g., missing marking guides, unclear instructions, redundant templates). Tag each bullet with the appropriate status.

For each column:
• assessment_instructions → judge whether instructions fully enable demonstration (maps), partially enable (partially_maps), or are missing/misaligned (does_not_map). Put brief notes citing the tool/section names from combined.json.
• marking_guide → decide presence and adequacy of marking guides/decision rules/model answers.
• assessment_instrument → decide whether there is an instrument to capture performance, assessor feedback, and outcome.

Provide clear, actionable rectification_recommendations (add/remove/update specific items; reference exact workbook/template/question numbers when available).

Count statuses across all PCs and fill traffic_light_totals.

If evidence is not present in combined.json, choose does_not_map and explain in notes. Do NOT invent content.

{
  "traffic_light_legend": {
    "maps": {"label":"Maps","color_hex":"#4CAF50"},
    "partially_maps": {"label":"Partially Maps","color_hex":"#FFC107"},
    "does_not_map": {"label":"Does not map","color_hex":"#F44336"}
  },
  "notes": "string",
  },
  "overall_comments": {
    "heading": "Overall Comments",
    "major_risks_intro": "Major risks to non-compliance identified are as follows:",
    "bullets": [
      {"text": "string", "status": "maps|partially_maps|does_not_map"}
    ]
  },
  "traffic_light_totals": {
    "maps": 0,
    "partially_maps": 0,
    "does_not_map": 0,
    "not_applicable": 0
}

Rules:
- Output only valid JSON in the above structure.
- Do not include explanations or text outside the JSON.
"""

    try:
        response = client.responses.parse(
            model="gpt-4.1",
            input=f"""{schema_instructions}

Input JSON:
{json.dumps(combined_json, indent=2)}
""",
            temperature=0
        )

        # Extract text output
        output_text = response.output_text.strip()

        try:
            output = json.loads(output_text)
            print("\033[32mSuccessfully parsed JSON output\033[0m")
        except json.JSONDecodeError:
            print("\033[31mModel did not return valid JSON. Saving raw text...\033[0m")
            output = {"raw_output": output_text}

        # Save result
        os.makedirs(os.path.dirname(output_file_path), exist_ok=True)
        with open(output_file_path, "w", encoding="utf-8") as f:
            json.dump(output, f, indent=4, ensure_ascii=False)

        print(f"\033[32m--------------------------------------> Compliance Validator JSON saved to {output_file_path}\033[0m")
        return output

    except Exception as e:
        print(f"\033[31mError during OpenAI response generation: {str(e)}\033[0m")
        return None


# Run directly
if __name__ == "__main__":
    input_file = "combined.json"   # update with actual path
    output_file = "TempData/compliance_validator_output.json"
    compliance_validator_agent(input_file, output_file)
