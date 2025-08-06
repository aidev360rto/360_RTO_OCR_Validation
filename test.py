element_text={
  "unit": {
    "modification_history": "Release 1: This version first released with BSB Business Services Training Package Version 7.0.",
    "application": "This unit describes the skills and knowledge required to take responsibility for conscious decision-making processes to contribute to own personal development in the workplace. The unit applies to individuals who require enhanced personal and social awareness skills within the workplace and personal situations. No licensing, legislative or certification requirements apply to this unit at the time of publication.",
    "unit_sector": "Critical Thinking & Problem Solving – Personal Effectiveness"
  },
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
      "description": "Develops texts dealing with complex ideas and concepts using specialised and detailed language to convey explicit information regarding personal development."
    },
    {
      "skill": "Enterprise and initiative",
      "description": "Identifies the implications of behaviour, language and other organisational responsibilities in carrying out own role."
    },
    {
      "skill": "Planning and organising",
      "description": "Takes responsibility for developing and implementing plans and processes to achieve organisational objectives, seeking feedback and advice, as required."
    }
  ],
  "performance_evidence": {
    "evidence_requirements": [
      "Develop and adapt one self-regulation plan to enhance workplace performance using understanding of emotional intelligence.",
      "Research and plan opportunities for own personal development.",
      "Identify and record areas for further development in own behaviour in relation to others.",
      "Interact and apply self-awareness with others as suitable to and within job role.",
      "Monitor progress of own interpersonal skills."
    ]
  },
  "knowledge_evidence": {
    "knowledge_evidence": [
      "Differences between positive and negative workplace behaviour.",
      "Types of interpersonal skills including managing emotions and reactions to ongoing work experiences.",
      "Interpersonal skill concepts.",
      "Factors affecting the development of attitudes and values.",
      "Features of personal motivations and implications for workplace development.",
      "Key feature of emotional intelligence in leading personal development."
    ]
  },
      "assessment_conditions": [
        {
            "assessment_conditions": [
                "Skills in this unit must be demonstrated in a workplace or simulated environment where the conditions are typical of those in a working environment in this industry.",
                "This includes access to challenges and situations to demonstrate the application of performance evidence.",
                "Assessors of this unit must satisfy the requirements for assessors in applicable vocational education and training legislation, frameworks and/or standards."
            ]
        }
    ]
}

from utils.State import OutputState
from Agent.EAPC_Agent import run_validation_mapping_tool

state = OutputState(extracted_uoc_json_output=element_text,vector_store_id="vs_6878efef8dc4819195f571c57086cb0c")

# print(state)
state=run_validation_mapping_tool(state)
print(state)


# Get value by index (e.g., 1 = second item)
value_at_index_1 = list(element_text.values())[1]
print(value_at_index_1) 
print(element_text)