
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
    "elements_and_performance_criteria": [
      {
        "element": "1. Evaluate personal development needs",
        "performance_criteria": [
          "1.1 Identify impact of personal motivations, attitudes and values on workplace relationships",
          "1.2 Analyse and record instances of personal interpersonal biases impacting workplace relationships",
          "1.3 Create a self-regulation management plan according to organisational policy",
          "1.4 Seek feedback on plan from relevant personnel and adjust as appropriate"
        ]
      },
      {
        "element": "2. Implement personal development techniques",
        "performance_criteria": [
          "2.1 Monitor impact on personal performance and on others according to self-regulation management plan",
          "2.2 Identify tasks and opportunities to contribute to the development of emotional intelligence in others",
          "2.3 Develop strategies for reviewing strengths and limitations of personal development"
        ]
      },
      {
        "element": "3. Review and refine personal development",
        "performance_criteria": [
          "3.1 Identify key areas to sustain health, growth and wellbeing and coping safely and efficiently in working environment",
          "3.2 Assess and document own interpersonal skills",
          "3.3 Review interpersonal styles and their impacts in the workplace",
          "3.4 Review and update self-regulation management plan"
        ]
      }
    ],
    "foundation_skills": [
      {
        "skill": "Writing",
        "description": "Develops texts dealing with complex ideas and concepts using specialised and detailed language to convey explicit information regarding personal development"
      },
      {
        "skill": "Enterprise and initiative",
        "description": "Identifies the implications of behaviour, language and other organisational responsibilities in carrying out own role"
      },
      {
        "skill": "Planning and organising",
        "description": "Takes responsibility for developing and implementing plans and processes to achieve organisational objectives, seeking feedback and advice, as required"
      }
    ],
    "performance_evidence": {
      "tasks": [
        "Develop and adapt one self-regulation plan to enhance workplace performance using understanding of emotional intelligence"
      ],
      "evidence_requirements": [
        "Research and plan opportunities for own personal development",
        "Identify and record areas for further development in own behaviour in relation to others",
        "Interact and apply self-awareness with others as suitable to and within job role",
        "Monitor progress of own interpersonal skills"
      ]
    },
    "knowledge_evidence": [
      "Differences between positive and negative workplace behaviour",
      "Types of interpersonal skills including managing emotions and reactions to ongoing work experiences",
      "Interpersonal skill concepts",
      "Factors affecting the development of attitudes and values",
      "Features of personal motivations and implications for workplace development",
      "Key feature of emotional intelligence in leading personal development"
    ],
    "assessment_conditions": {
      "description": "Skills in this unit must be demonstrated in a workplace or simulated environment where the conditions are typical of those in a working environment in this industry. This includes access to challenges and situations to demonstrate the application of performance evidence. Assessors of this unit must satisfy the requirements for assessors in applicable vocational education and training legislation, frameworks and/or standards."
    }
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
