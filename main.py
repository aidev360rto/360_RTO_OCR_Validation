from utils.State import InputState,OutputState
from utils.Node.UoC_section_extraction import extract_uoc
from utils.Node.TG_embedding_ai import create_vector_store_node
from Agent.EAPC_Agent import run_validation_mapping_tool
from Agent.FS_Agent import fs_agent
from Agent.PE_Agent import pe_agent
from Agent.KE_Agent import ke_agent
from Agent.AC_Agent import ac_agent



from langgraph.graph import StateGraph, END, START

builder = StateGraph(input=InputState,output=OutputState)

# Define nodes
builder.add_node("extract_uoc", extract_uoc)
builder.add_node("create_vector_store", create_vector_store_node)
builder.add_node("run_validation_mapping_tool", run_validation_mapping_tool)
builder.add_node("fs_agent", fs_agent)
builder.add_node("pe_agent", pe_agent)
builder.add_node("ke_agent", ke_agent)
builder.add_node("ac_agent", ac_agent)

# Set entry and edges
# builder.add_edge(START, "extract_uoc")  
# builder.add_edge("extract_uoc", "create_vector_store")
# builder.add_edge("create_vector_store", "run_validation_mapping_tool")
# builder.add_edge("run_validation_mapping_tool", "fs_agent")
# builder.add_edge("fs_agent", "pe_agent")
# builder.add_edge("pe_agent", "ke_agent")
# builder.add_edge("ke_agent", "ac_agent")
# builder.add_edge("ac_agent", END)

builder.add_edge(START, "extract_uoc")  
builder.add_edge("extract_uoc", "create_vector_store")
builder.add_edge("create_vector_store", "run_validation_mapping_tool")
builder.add_edge("create_vector_store", "fs_agent")
builder.add_edge("create_vector_store", "pe_agent")
builder.add_edge("create_vector_store", "ke_agent")
builder.add_edge("create_vector_store", "ac_agent")
builder.add_edge("pe_agent", END)
builder.add_edge("run_validation_mapping_tool", END)
builder.add_edge("fs_agent", END)
builder.add_edge("ke_agent", END)
builder.add_edge("ac_agent", END)


graph = builder.compile()






# # Prepare input state for LangGraph
# input_state = InputState(
#     uoc_file_path="D:/ATVValidationTool2/ATV5/scr/data/uoc.docx",
#     tg_file_path="D:/ATVValidationTool2/ATV5/scr/Data/Trainer_guide.docx"
# )

# result = graph.invoke(input_state)
# print(result["eapc_agent_output"])
# # Access individual outputs
# print("EAPC Output:", result.get("eapc_agent_output"))
# print("FS Agent Output:", result.get("fs_agent_output"))
# print("PE Agent Output:", result.get("pe_agent_output"))

