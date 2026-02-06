def filter_uoc_data(uoc_data: dict) -> dict:
    """
    Filters the extracted_uoc_json_output to limit the number of points
    passed to the agents in the demo workflow to a bare minimum.
    Target: 1 Element, 2 Performance Criteria.
    """
    if not uoc_data or not isinstance(uoc_data, dict):
        return uoc_data
    
    filtered_data = uoc_data.copy()
    
    if "elements_and_performance_criteria" in filtered_data:
        elements = filtered_data["elements_and_performance_criteria"]
        if isinstance(elements, list):
            filtered_elements = [e.copy() for e in elements[:1]]
            for element in filtered_elements:
                if isinstance(element, dict) and "performance_criteria" in element:
                    pc = element["performance_criteria"]
                    if isinstance(pc, list):
                        element["performance_criteria"] = pc[:2]
            filtered_data["elements_and_performance_criteria"] = filtered_elements

    if "foundation_skills" in filtered_data:
        fs = filtered_data["foundation_skills"]
        if isinstance(fs, list):
            filtered_data["foundation_skills"] = fs[:2]

    if "performance_evidence" in filtered_data:
        pe = filtered_data["performance_evidence"]
        if isinstance(pe, list):
            filtered_data["performance_evidence"] = pe[:2]

    if "knowledge_evidence" in filtered_data:
        ke = filtered_data["knowledge_evidence"]
        if isinstance(ke, list):
            filtered_data["knowledge_evidence"] = ke[:2]
        elif isinstance(ke, dict) and "knowledge_evidence" in ke:
             ke_list = ke["knowledge_evidence"]
             if isinstance(ke_list, list):
                 new_ke = ke.copy()
                 new_ke["knowledge_evidence"] = ke_list[:2]
                 filtered_data["knowledge_evidence"] = new_ke

    if "assessment_conditions" in filtered_data:
        ac = filtered_data["assessment_conditions"]
        if isinstance(ac, list):
            filtered_data["assessment_conditions"] = ac[:2]
        elif isinstance(ac, dict) and "sub_point" in ac:
             new_ac = ac.copy()
             if "sub_point" in new_ac and isinstance(new_ac["sub_point"], list):
                 new_ac["sub_point"] = new_ac["sub_point"][:2]
             filtered_data["assessment_conditions"] = new_ac

    return filtered_data
