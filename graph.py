import sqlite3

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

import config
from agents.approval import (auto_clear, csm_approval, csr_validation,
                             request_validation, route_after_csr)
from agents.main_agent import main_agent
from agents.outputs import outputs
from agents.state import CaseState


def build_graph(checkpointer=None):
    g = StateGraph(CaseState)
    for name, fn in [("main_agent", main_agent), ("request_validation", request_validation),
                     ("csr_validation", csr_validation), ("csm_approval", csm_approval),
                     ("auto_clear", auto_clear), ("outputs", outputs)]:
        g.add_node(name, fn)
    g.add_edge(START, "main_agent")                       # one agent does the orchestration
    g.add_conditional_edges(
        "main_agent",
        lambda s: "request_validation" if (config.REQUIRE_APPROVAL_FOR_ALL or s["recommendation"]["needs_approval"]) else "auto_clear",
        ["request_validation", "auto_clear"])
    g.add_edge("request_validation", "csr_validation")    # human gate 1
    g.add_conditional_edges("csr_validation", route_after_csr, ["csm_approval", "outputs"])
    g.add_edge("csm_approval", "outputs")                 # human gate 2
    g.add_edge("auto_clear", "outputs")
    g.add_edge("outputs", END)
    return g.compile(checkpointer=checkpointer)


def default_checkpointer():
    conn = sqlite3.connect(config.CHECKPOINT_DB(), check_same_thread=False, timeout=15)
    return SqliteSaver(conn)
