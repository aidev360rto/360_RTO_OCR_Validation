from utils.State import InputState, OutputState
from utils.Node.UoC_section_extraction import extract_uoc
from utils.Node.TG_embedding_ai import create_vector_store_node
from Agent.summary_report_agent import summary_agent
from Agent.EAPC_Agent import eapc_agent
from Agent.FS_Agent import fs_agent
from Agent.PE_Agent import pe_agent
from Agent.KE_Agent import ke_agent
from Agent.AC_Agent import ac_agent
from Agent.CV_Agent import cv_agent
from Agent.mapping_agent import mapping_agent
from Agent.rectification_plan_agent import rectification_plan_agent
from utils.Tools import append_json_to_file
from utils.task_index import annotate_review_flags, ruleset_v2_enabled
from langgraph.graph import StateGraph, END, START
import json
from utils.persistence import persist_agent_output

MAX_RETRIES = 2
output_file = "combined.json"

def route_agent_response(agent_output, agent_name: str, state: dict):
    """
    Decide where to go based on agent output.
    Rules:
      - JSON:
          - len < 200 → retry
          - len >= 200 → END
      - Text:
          - always retry (until MAX_RETRIES)
    """
    retries_key = f"{agent_name}_retries"
    retries = state.get(retries_key, 0)

    # --- Try parse JSON if string ---
    parsed = None
    if isinstance(agent_output, str):
        try:
            parsed = json.loads(agent_output)
        except json.JSONDecodeError:
            parsed = None

    # --- JSON case ---
    if isinstance(agent_output, (dict, list)) or parsed is not None:
        obj = parsed if parsed is not None else agent_output
        json_str = json.dumps(obj)
        length = len(json_str)

        if length < 200:
            if retries >= MAX_RETRIES:
                print(f"[{agent_name}] JSON <200 but max retries reached → END")
                return "cv_agent"
            state[retries_key] = retries + 1
            print(f"[{agent_name}] JSON <200 chars (len={length}) → Retry {retries+1}")
            return agent_name
        else:
            # Ruleset v2: flag blocks citing evidence that is not in the uploaded
            # documents, or saying evidence could not be located, for human review.
            if ruleset_v2_enabled():
                try:
                    obj = annotate_review_flags(obj, state.get("task_index"))
                    json_str = json.dumps(obj)
                except Exception as e:
                    print(f"[{agent_name}] Review flag check failed: {e}")

            # Persist to DB in real time when processing_run_id is available
            try:
                from utils.persistence import persist_agent_output
                obj = obj if isinstance(obj, (dict, list)) else json.loads(json_str)
                processing_run_id = state.get('processing_run_id')
                execution_order = state.get(f"{agent_name}_execution_order", 0)
                if processing_run_id:
                    persist_agent_output(agent_name, obj, processing_run_id, execution_order)
                    # increment execution order for subsequent retries
                    state[f"{agent_name}_execution_order"] = execution_order + 1
                    print(f"success========================================",agent_name)
                    append_json_to_file(json_str, output_file)
                else:
                    append_json_to_file(json_str, output_file)
            except Exception as e:
                print(f"Error persisting agent output: {e}")
                append_json_to_file(json_str, output_file)
                    
            return "cv_agent"

    # --- Text case ---
    if isinstance(agent_output, str):
        if retries >= MAX_RETRIES:
            print(f"[{agent_name}] Text output but max retries reached → END")
            return "cv_agent"
        state[retries_key] = retries + 1
        print(f"[{agent_name}] Text output detected (len={len(agent_output)}) → Retry {retries+1}")
        return agent_name

    # --- Fallback ---
    print(f"[{agent_name}] Unknown output type ({type(agent_output)}) → END")
    return "cv_agent"


builder = StateGraph(input=InputState, output=OutputState)

# --- Nodes ---
builder.add_node("extract_uoc", extract_uoc)
builder.add_node("create_vector_store", create_vector_store_node)
builder.add_node("summary_agent", summary_agent)
builder.add_node("eapc_agent", eapc_agent)
builder.add_node("fs_agent", fs_agent)
builder.add_node("pe_agent", pe_agent)
builder.add_node("ke_agent", ke_agent)
builder.add_node("ac_agent", ac_agent)


def cv_agent_wrapper(state):
    result = cv_agent(state)
    output = result.get("cv_agent_output")
    if output:
        try:
            processing_run_id = state.get('processing_run_id')
            if processing_run_id:
                persist_agent_output("cv_agent", output, processing_run_id)
                print(f"[{'cv_agent'}] Persisted output for run {processing_run_id}")
        except Exception as e:
            print(f"Error persisting cv_agent output: {e}")
    return result

def mapping_agent_wrapper(state):
    result = mapping_agent(state)
    output = result.get("mapping_agent_output")
    if output:
        try:
            processing_run_id = state.get('processing_run_id')
            if processing_run_id:
                persist_agent_output("mapping_agent", output, processing_run_id)
                print(f"[{'mapping_agent'}] Persisted output for run {processing_run_id}")
        except Exception as e:
            print(f"Error persisting mapping_agent output: {e}")
    return result

builder.add_node("cv_agent", cv_agent_wrapper)
builder.add_node("mapping_agent", mapping_agent_wrapper)

def rectification_plan_wrapper(state):
    result = rectification_plan_agent(state)
    if result is None:
        # Agent failed — do not crash the graph, return empty result
        print("[rectification_plan_agent] Agent returned None, skipping persistence")
        return {"rectification_plan_output": None}
    output = result.get("rectification_plan_output")
    if output:
        try:
            processing_run_id = state.get('processing_run_id')
            if processing_run_id:
                persist_agent_output("rectification_plan_agent", output, processing_run_id)
                print(f"[{'rectification_plan_agent'}] Persisted output for run {processing_run_id}")
        except Exception as e:
            print(f"Error persisting rectification_plan_agent output: {e}")
    return result

builder.add_node("rectification_plan_agent", rectification_plan_wrapper)



#--- Graph Edges ---
def route_after_vector_store(state):
    if state.get("status") == "error" or not state.get("vector_store_id"):
        error = state.get("error") or "Vector store was not created for the Trainer Guide"
        print(f"[create_vector_store] Aborting pipeline: {error}")
        return "failed"
    return "continue"


builder.add_edge(START, "extract_uoc")  
builder.add_edge("extract_uoc", "create_vector_store")
builder.add_conditional_edges(
    "create_vector_store",
    route_after_vector_store,
    {
        "continue": "summary_agent",
        "failed": END,
    },
)

for agent in ["eapc_agent", "fs_agent", "pe_agent", "ke_agent", "ac_agent"]:
    builder.add_edge("summary_agent", agent)

    builder.add_conditional_edges(
        agent,
        lambda state, agent_name=agent: route_agent_response(
            state.get(f"{agent_name}_output"),
            agent_name,
            dict(state)  # Convert to dict to ensure proper access
        ),
        {
            agent: agent, 
            "cv_agent": "cv_agent"  
        }
    )

builder.add_edge("cv_agent", "mapping_agent")
builder.add_edge("mapping_agent", "rectification_plan_agent")
builder.add_edge("rectification_plan_agent", END)
graph = builder.compile()
