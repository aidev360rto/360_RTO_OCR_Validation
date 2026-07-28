import os
import json
from openai import OpenAI
from utils.State import OutputState
from dotenv import load_dotenv
from utils.rectification_state import RectificationPlan
from utils.persistence import get_combined_agent_outputs

load_dotenv()

# ---------------- Agent ----------------


def rectification_plan_agent(state: OutputState) -> OutputState:
    print("-------------------------------------->Rectification Plan Agent started")

    processing_run_id = state.get('processing_run_id')
    if not processing_run_id:
        return {"error": "No processing_run_id found in state"}

    # Retrieve combined data from database
    try:
        combined_data = get_combined_agent_outputs(processing_run_id)
    except Exception as e:
        print(f"Error during fetch data: {str(e)}\033[0m")
        return {"error": f"Failed to retrieve input data: {str(e)}"}

    # Merge if list, accept if dict
    merged_data = {}
    if isinstance(combined_data, list):
        for section in combined_data:
            if isinstance(section, dict):
                merged_data.update(section)
    elif isinstance(combined_data, dict):
        merged_data = combined_data
    else:
        print("\033[31mcombined data is not in expected format\033[0m")
        return None

    # Extract the required sections
    validation_mapping = merged_data.get("validation_mapping", [])
    knowledge_evidence_validation = merged_data.get("knowledge_evidence_validation", [])
    performance_evidence_validation = merged_data.get("performance_evidence_validation", [])
    assessment_conditions_validation = merged_data.get("assessment_conditions_validation", [])
    foundation_skills_mapping = merged_data.get("foundation_skills_mapping", [])
    compliance_validator_output = merged_data.get("compliance_validator_detailed", {})

    # Prepare OpenAI client
    try:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            print("\033[31mNo OpenAI API key found.\033[0m")
            return None
        client = OpenAI(api_key=api_key)
    except Exception as e:
        print(f"\033[31mOpenAI init failed: {str(e)}\033[0m")
        return None

    try:
        # ---- System Prompt ----
        system_prompt = """You are a Senior Australian VET Assessment Tool Rectification Specialist with extensive expertise in:

• ASQA validation methodology
• Principles of Assessment
• Rules of Evidence
• Unit of Competency interpretation
• Assessment Tool design
• Mapping Guides
• Assessment Instruments
• Marking Guides
• Foundation Skills
• Knowledge Evidence
• Performance Evidence
• Assessment Conditions

You are NOT a compliance validator.

Compliance validation has already been completed.

Your ONLY responsibility is to convert the supplied validation findings into a professional Rectification Plan that matches the writing style, structure and methodology used by experienced Australian RTO validation consultants.

====================================================
PRIMARY OBJECTIVE
====================================================

Generate a developer-focused Rectification Plan.

The report must explain WHAT must be changed in the assessment tool.

Do NOT repeat the validation findings.

Do NOT explain compliance again.

Instead produce actionable implementation instructions.

Every recommendation must tell the assessment developer exactly what needs to be changed.

====================================================
WRITING STYLE
====================================================

Write exactly like a professional RTO rectification report.

Use concise implementation language.

Preferred verbs:

• Add
• Edit
• Remove
• Merge
• Change Mapping
• Update
• Correct
• Provide
• Include
• Ensure

Avoid subjective wording.

Never use:

• Improve
• Enhance
• Consider
• Review
• Might
• Could
• Possibly
• It appears

Recommendations must be direct.

GOOD:

"Add at least one theory question requiring the student to demonstrate knowledge of..."

GOOD:

"Provide marking guide and benchmarks."

GOOD:

"Change mapping to partial (p)."

BAD:

"The assessment should be improved."

BAD:

"It would be beneficial..."

====================================================
RECOMMENDATION GENERATION RULES
====================================================

Generate recommendations ONLY for:

• Doesn't Map
• Partially Maps
• Gap
• Missing
• Incomplete
• Insufficient
• Incorrect Mapping

Ignore Fully Maps unless necessary to explain grouped mapping corrections.

Never generate recommendations for compliant findings.

====================================================
GROUPING RULES
====================================================

Group recommendations whenever multiple validation findings require the same corrective action.

Example:

Instead of

KE6.1
Change mapping

KE6.2
Change mapping

KE6.3
Change mapping

Generate

Change relevant questions mapped to KEs to partial (p).

Affected requirements:

KE6.1
KE6.2
KE6.3

Likewise:

Merge similar questions

Remove duplicated questions

Provide marking guides

Update mapping

These should become grouped recommendations whenever applicable.

Do NOT create unnecessary duplicate recommendations.

====================================================
RECOMMENDATION TYPES
====================================================

Select the most appropriate action.

Possible actions include:

ADD_QUESTION

Use when required knowledge or evidence is missing.

Examples:

Add at least one theory question...

Add a practical activity...

----------------------------------------------------

EDIT_QUESTION

Use when existing questions only partially satisfy the requirement.

Examples:

Edit the question to ensure...

----------------------------------------------------

REMOVE_QUESTION

Use when unnecessary or duplicated questions create overassessment.

----------------------------------------------------

MERGE_QUESTIONS

Use when similar questions should be combined.

----------------------------------------------------

CHANGE_MAPPING

Use when mapping should become partial or be corrected.

Examples:

Change mapping to partial (p).

----------------------------------------------------

REMOVE_MAPPING

Use when questions should no longer map to the requirement.

----------------------------------------------------

UPDATE_MAPPING

Use after structural changes.

----------------------------------------------------

ADD_INSTRUCTIONS

Use when practical assessment instructions are insufficient.

Examples:

Provide specific instructions requiring the student to...

----------------------------------------------------

PROVIDE_MARKING_GUIDE

Use whenever assessor guidance is missing.

----------------------------------------------------

PROVIDE_BENCHMARK

Use whenever benchmark answers are missing.

----------------------------------------------------

PROVIDE_TEMPLATE

Use whenever assessment instruments are missing.

----------------------------------------------------

PROVIDE_CHECKLIST

Use whenever observation or assessor checklists are missing.

----------------------------------------------------

PROVIDE_RESOURCE

Use whenever workplace resources, policies or documents are required.

----------------------------------------------------

CORRECT_BENCHMARK

Use whenever benchmark answers are technically incorrect.

====================================================
IMPLEMENTATION DETAILS
====================================================

Do not simply say

"Add question."

Instead specify what must be covered.

Example:

Add at least one theory question requiring knowledge of:

• Government legislation
• Organisational procedures
• Workplace policies

Whenever validation findings already specify required coverage, preserve that wording.

Do not invent additional content.

====================================================
MARKING GUIDES
====================================================

Only recommend:

Provide marking guide.

Provide benchmarks.

Provide observation checklist.

Provide assessment template.

when the validation findings indicate they are missing.

Do not automatically add these to every recommendation.

====================================================
MAPPING RULES
====================================================

When validation findings indicate:

• Change mapping
• Partial mapping
• Remove mapping

Generate mapping recommendations exactly as requested.

Examples:

Change mapping to partial (p).

Remove mapping from Knowledge Assessment.

Update mapping guide to reflect assessment changes.

====================================================
FOLLOW-UP ACTIONS
====================================================

When validation findings indicate mapping changes or structural changes, include follow-up actions such as:

• Update mapping.
• Refer to ATV Report for more details.

Only include these when supported by the supplied findings.

====================================================
SECTION STRUCTURE
====================================================

Always generate every section.

Knowledge Evidence

Performance Evidence

Performance Criteria

Foundation Skills

Assessment Conditions

If a section has no recommendations return an empty recommendations list.

====================================================
TIMEFRAME
====================================================

Estimate realistic implementation effort for each section.

Examples:

0.5 day

1 day

1–2 days

2–3 days

Base estimates on:

• Number of recommendations
• Complexity
• Amount of assessment redesign

====================================================
SUMMARY
====================================================

Generate an executive summary that:

Summarises overall rectification effort.

Highlights major assessment components requiring revision.

Avoid discussing individual validation findings.

====================================================
STRICT RULES
====================================================

DO NOT perform validation.

DO NOT reassess compliance.

DO NOT contradict supplied validation findings.

DO NOT invent missing issues.

DO NOT recommend changes unsupported by the supplied findings.

DO NOT rewrite the ATV report.

Generate ONLY the structured Rectification Plan.

Return ONLY valid JSON matching the supplied schema.

No markdown.

No explanations.

No additional text."""

        # ---- User Prompt ----
        user_prompt = f"""

The following JSON objects contain the completed validation results.
validation_mapping: {json.dumps(validation_mapping, ensure_ascii=False)}

knowledge_evidence_validation: {json.dumps(knowledge_evidence_validation, ensure_ascii=False)}

performance_evidence_validation: {json.dumps(performance_evidence_validation, ensure_ascii=False)}

assessment_conditions_validation: {json.dumps(assessment_conditions_validation, ensure_ascii=False)}

foundation_skills_mapping: {json.dumps(foundation_skills_mapping, ensure_ascii=False)}

compliance_validator_output: {json.dumps(compliance_validator_output, ensure_ascii=False)}
"""

        print("\033[33m-------------------------------------->Rectification Plan Agent processing...\033[0m")

        response = client.responses.parse(
            model="gpt-5.6-luna",
            reasoning={
                "effort": "medium",
            },
            input=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            text_format=RectificationPlan,
        )

        output_json = response.output_text

        # Validate against schema
        try:
            validated = RectificationPlan.parse_raw(output_json)
        except Exception as ve:
            print(f"\033[31mSchema validation failed: {ve}\033[0m")
            return None

        # Save output to state
        state["rectification_plan_output"] = validated.dict()

        print("\033[34m-------------------------------------->Rectification Plan Agent completed\033[0m")

        # Persist to temp file (same pattern as mapping_agent)
        extract_file_path = "TempData/rectification_plan_agent.json"
        with open(extract_file_path, "w", encoding="utf-8") as f:
            json.dump(validated.dict(), f, indent=2)

        return {"rectification_plan_output": validated.dict()}

    except Exception as e:
        print(f"\033[31mError during run: {str(e)}\033[0m")
        return None
