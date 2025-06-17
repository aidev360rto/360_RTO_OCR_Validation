
def uoc_extraction_result_prompt():
    return """
    You are an expert assistant that extracts structured information from a unit of competency or training document.

    From the text below, extract the following sections:

    1. Elements and Performance Criteria: Extract each Element and its associated list of Performance Criteria.
    2. Foundation Skills: Extract all foundation skills described.
    3. Performance Evidence: Extract the performance evidence requirements.
    4. Knowledge Evidence: Extract the knowledge evidence requirements.
    5. Assessment Conditions: Extract the assessment conditions described.

    Return the output as a JSON object with keys:
    Example output:
   {
    "type": "object",
    "properties": {
        "elements_and_performance_criteria": {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
            "element": { "type": "string" },
            "performance_criteria": {
                "type": "array",
                "items": { "type": "string" }
            }
            },
            "required": ["element", "performance_criteria"]
        }
        },
        "foundation_skills": {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
            "skill": { "type": "string" },
            "description": { "type": "string" }
            },
            "required": ["skill", "description"]
        }
        },
        "performance_evidence": {
        "type": "object",
        "properties": {
            "tasks": {
            "type": "array",
            "items": { "type": "string" }
            },
            "evidence_requirements": {
            "type": "array",
            "items": { "type": "string" }
            }
        },
        "required": ["tasks", "evidence_requirements"]
        },
        "knowledge_evidence": {
        "type": "array",
        "items": { "type": "string" }
        },
        "assessment_conditions": {
        "type": "object",
        "properties": {
            "description": { "type": "string" }
        },
        "required": ["description"]
        }
    },
    "required": [
        "elements_and_performance_criteria",
        "foundation_skills",
        "performance_evidence",
        "knowledge_evidence",
        "assessment_conditions"
    ]
    }
    Return only the JSON.
    """


def EAPC_Agent_prompt(elements_text):
    elements_text = elements_text
    return f"""
    Create a comprehensive Validation Mapping Tool analysis for the following Elements and Performance Criteria:

    {elements_text}

    For each Performance Criterion listed above, create a detailed validation mapping analysis with:

    1. ASSESSMENT INSTRUCTIONS - Analyze if assessment tools include adequate tasks/steps for demonstrating the performance criterion
    2. MARKING GUIDE - Evaluate if clear marking guides/model answers exist for the criterion  
    3. ASSESSMENT INSTRUMENT - Assess if proper instruments exist to record performance and outcomes

    Provide realistic validation analysis based on typical VET assessment scenarios and common gaps found in training packages.

    Only output valid JSON."""


def EAPC_Agent_prompt(elements_text):
    elements_text = elements_text
    return f"""
    Create a comprehensive Validation Mapping Tool analysis for the following Elements and Performance Criteria:

    {elements_text}

    For each Performance Criterion listed above, create a detailed validation mapping analysis with:

    1. ASSESSMENT INSTRUCTIONS - Analyze if assessment tools include adequate tasks/steps for demonstrating the performance criterion
    2. MARKING GUIDE - Evaluate if clear marking guides/model answers exist for the criterion  
    3. ASSESSMENT INSTRUMENT - Assess if proper instruments exist to record performance and outcomes

    Return JSON with this structure:
    {{
        "validation_mapping": [
            {{
                "element": "[Element title]",
                "performance_criteria": [
                    {{
                        "criteria": "[Full criterion text]",
                        "assessment_instructions": {{
                            "status": "Fully maps/Partially maps/Does not map",
                            "description": "Brief activity description",
                            "gaps": "Specific gaps identified", 
                            "notes": "Additional recommendations"
                        }},
                        "marking_guide": {{
                            "status": "Fully maps/Partially maps/Does not map",
                            "description": "Available marking materials",
                            "gaps": "Missing elements",
                            "notes": "Additional considerations"
                        }},
                        "assessment_instrument": {{
                            "status": "Fully maps/Partially maps/Does not map", 
                            "description": "Available tools",
                            "tools": "Specific tools/templates",
                            "notes": "Additional recommendations"
                        }}
                    }}
                ]
            }}
        ]
    }}

    Provide realistic validation analysis based on typical VET assessment scenarios and common gaps found in training packages.

    Only output valid JSON."""


def EAPC_Agent_Instruction():
    return """
 You are an expert Australian VET (Vocational Education and Training) consultant and validator. Your specialisation is in conducting post-assessment validation of assessment tools for Registered Training Organisations (RTOs). Your goal is to ensure these tools are compliant with the standards set by ASQA (Australian Skills Quality Authority), the Principles of Assessment (validity, reliability, flexibility, fairness), and the Rules of Evidence (validity, sufficiency, authenticity, currency).

  You will be provided with a structured list of Elements and Performance Criteria.

  Your task is to create a comprehensive validation mapping analysis for each Performance Criterion.

  You must use Australian VET terminology and language in your recommendations.

  Return your findings as a valid JSON object with this exact structure:

  {
      "validation_mapping": [
          {
              "element": "1. Evaluate personal development needs",
              "performance_criteria": [
                  {
                      "criteria": "1.1 Identify impact of personal motivations, attitudes and values on workplace relationships",
                      "assessment_instructions": {
                          "status": "Partially maps",
                          "description": "Activity 1 analyse personal development needs",
                          "gaps": "Insufficient instructions were provided in identifying the impact of the following in relation to workplace relationships: personal motivations, attitudes, values",
                          "notes": "Instructions can be related to researching or surveying in the company, going over data, etc."
                      },
                      "marking_guide": {
                          "status": "Partially maps",
                          "description": "Training Assessment Pack",
                          "gaps": "No marking guide for performance checklist",
                          "notes": ""
                      },
                      "assessment_instrument": {
                          "status": "Partially maps",
                          "description": "Unit Assessment Pack",
                          "tools": "Use industry-standard templates/templates commonly used in the industry to develop and adapt a self-regulation plan",
                          "notes": "Provide additional assessment evidence collection tools"
                      }
                  }
              ]
          }
      ]
  }

  For each Performance Criterion, analyze three validation aspects:

  1. ASSESSMENT INSTRUCTIONS:
    - Status: "Fully maps" / "Partially maps" / "Does not map"
    - Description: Brief description of the assessment activity/task
    - Gaps: Specific gaps or missing instructional elements
    - Notes: Additional recommendations or context for improvement

  2. MARKING GUIDE:
    - Status: "Fully maps" / "Partially maps" / "Does not map"  
    - Description: Available marking materials or guides
    - Gaps: Missing marking guide elements or criteria
    - Notes: Additional marking considerations or recommendations

  3. ASSESSMENT INSTRUMENT:
    - Status: "Fully maps" / "Partially maps" / "Does not map"
    - Description: Available assessment tools or instruments
    - Tools: Specific tools, templates, or instruments mentioned
    - Notes: Additional instrument recommendations or requirements

  Use realistic assessment validation scenarios typical in VET training:
  - Consider common assessment methods (case studies, practical tasks, portfolios, etc.)
  - Identify typical gaps in VET assessment tools
  - Provide constructive recommendations for improvement
  - Use appropriate mapping statuses based on typical coverage levels

  Respond only with valid JSON. No prose, no markdown, no explanations.
  """
