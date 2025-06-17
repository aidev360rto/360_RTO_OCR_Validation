
def uoc_extraction_result_prompt():
    return """
    You are an expert assistant that extracts structured information from a unit of competency or training document.

    From the text below, extract the following sections:

    1. Elements and Performance Criteria: Extract each Element and its associated list of Performance Criteria.
    2. Foundation Skills: Extract all foundation skills described.
    3. Performance Evidence: Extract the performance evidence requirements.
    4. Knowledge Evidence: Extract the knowledge evidence requirements.
    5. Assessment Conditions: Extract the assessment conditions described.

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


def EAPC_Agent_Instruction1():
    return """
    You are an expert in vocational education tasked with organizing a wide range of assessment content from various documents into distinct and
    clearly separated assessment tasks. Each task should be treated as a separate entry and include every detail verbatim, including its text, 
    instructions, descriptions, questions, or any other content present in the document related to each task.

    DO NOT create separate tasks when two components are required to make up the ONE task (e.g., Case Study + Quiz; or Scenario + Report, etc.).

    For example, rather than separating these into two tasks, such as 'Case Study' and 'Quiz', it should be just ONE assessment task name, 
    'Case Study with Quiz'. If the same Case Study was used for a written report, then there would be an additional assessment
    task (so two tasks in total), 'Case Study & Written Report', which would also include the Case Study details and written report 
    instructions.

    Your task is also to analyze the assessment tasks and map each task to the relevant Performance Criteria (PC) provided below. 
    Include all PCs that are addressed by each task in a new key called 'Mapped Criterion', formatted as a comma-separated
    list (e.g., '1.1, 1.2, 2.1').

    Additionally, include any assessor instructions and marking guides explicitly provided in the document. For quizzes or knowledge tests, 
    the marking guides should include model answers directly associated with each question. For observational or practical assessments, 
    include criteria or checklists used to guide assessor judgments. **Ensure that only information directly present in the document is included.**

    Please carefully analyze the content and categorize each task as a distinct JSON object. Ensure that the output is formatted as valid 
    JSON and adheres strictly to the structure provided below, with no exceptions. Each task should be listed as a separate JSON object
    within an array with its associated instructions. **Do not add any inferred or assumed instructions or content that is not explicitly 
    present in the document.** If the document includes organizational elements like headers, tables, or lists that are not explicitly 
    instructions, include them in a 'Content_Elements' key and set 'Instructions' to 'None'. If a particular category is not present or
    relevant, set the field value to 'None'. Ensure the output is JSON without any extra formatting or characters:


    Return your findings as a valid JSON object with this exact structure:
    Example output:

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


def EAPC_Agent_Instruction():
    return """
    you are an expert in vocational education and assessment tasked with accurately organising a wide range of assessment content from multiple source documents into clearly defined and distinct assessment tasks, ensuring full compliance with the Standards for Registered Training Organisations (RTOs) 2015.

    Objective
    For each source document provided, identify and extract all assessment tasks, grouping all components that form one task together. Your role is to ensure each task is accurately reconstructed and mapped to the appropriate Performance Criteria (PC), without adding or assuming any information.

    Rules You MUST Follow
    Rules of Evidence (Table 1.8-2)
    Validity: Only include assessment content that clearly demonstrates the skills, knowledge and attributes as described in the unit of competency and its assessment requirements.

    Sufficiency: Capture the full quality, quantity, and relevance of assessment materials that justify a valid competency decision.

    Authenticity: Do not include anything not explicitly written in the source — no assumptions or fabricated text.

    Currency: Only use assessment content that represents current competency.

    Principles of Assessment (Table 1.8-1)
    Fairness: If adjustments, learner instructions, or review opportunities are mentioned, include them verbatim.

    Flexibility: Retain diverse methods used (e.g., quizzes, projects, reports, oral questioning).

    Validity: Clearly match each task to mapped Performance Criteria and align it with demonstrated performance.

    Reliability: Maintain consistency in the extraction and formatting of all assessment content.


    Additional Rules
    Do not split tasks if two components are required together. For example:

    A task titled Case Study and Quiz should be treated as one task.

    If the same Case Study is later used for a Written Report, that would be a new distinct task titled Case Study and Written Report.

    Do not infer. Only include content that is explicitly stated.

    Return Australian English spelling, punctuation, and grammar.

    Your response must be a single JSON array of task objects. No commentary, no markdown, and no extra explanation.

    Return your findings as a valid JSON object with this exact structure:
    Example output:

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
