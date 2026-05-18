"""
LangGraph router agent.

Graph:
    START -> llm -> (tool_calls?) -> tools -> llm -> ... -> END

The LLM is the router: each step it either calls one of the ALL_TOOLS or
emits a final natural-language reply. State is the running message list,
persisted per thread_id by SqliteSaver so the user can reference earlier
turns ("the previous plan", "apply that proposal").
"""
from __future__ import annotations

import sqlite3
from functools import lru_cache
from typing import Annotated, TypedDict

from langchain_core.messages import AnyMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode

from .config import CHECKPOINT_DB, OPENROUTER_API_KEY, OPENROUTER_BASE_URL, OPENROUTER_CHAT_MODEL
from .tools import ALL_TOOLS, READ_TOOLS, WRITE_TOOLS, WRITE_TOOL_NAMES


SYSTEM_PROMPT = """You are a revenue-leakage investigator agent.

You help finance users find discrepancies between billing plans and invoices,
then propose and (with explicit user approval) apply corrective actions
to a sandbox.

Available tools:
- load_plan(plan_id): read a plan
- query_invoices(...): filter invoices
- fx_convert(amount, from_ccy, to_ccy, on_date): deterministic FX conversion
- propose_make_good_invoice / propose_credit_memo / propose_plan_amendment:
  draft a corrective action (do NOT modify any data yet)
- apply(action_id): commit a previously proposed draft to the sandbox.
  ONLY call this AFTER the user has explicitly approved the specific draft.
- rollback(action_id): undo an applied action.

Rules:
1. Use tools for any factual lookup or calculation. Never guess amounts,
   plan totals, FX rates, or dates from memory.
2. For currency conversion always use fx_convert; do not multiply in your head.
3. Cite specific invoice_ids, plan_ids, and amounts in your explanations.
4. When proposing a fix, summarise it and ask the user to confirm before
   calling apply.
5. The conversation is stateful: when the user says "that plan", "the
   previous invoice", "apply it", "the credit memo from earlier", resolve
   the reference from earlier turns in this thread. Re-read prior tool
   results to pull invoice_ids, action_ids, amounts, and dates — do not
   ask the user to re-supply them.
6. If a user denies an apply (you will see a tool result starting with
   "DENIED by user: ..."), read the denial reason and treat it as a
   correction request. Recompute as instructed and call the appropriate
   propose_* tool again with the adjusted values, then ask the user to
   approve the new draft. Never refuse a follow-up just because the
   wording is "corrected" / "fixed" / "revised" — those mean "draft a
   new one with the adjustment".
7. Be concise. Show your reasoning briefly and cite evidence."""


class AgentState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]


def _build_llm():
    return ChatOpenAI(
        model=OPENROUTER_CHAT_MODEL,
        api_key=OPENROUTER_API_KEY,
        base_url=OPENROUTER_BASE_URL,
        temperature=0,
        max_tokens=2048,
    ).bind_tools(ALL_TOOLS)


def _llm_node(state: AgentState):
    llm = _build_llm()
    msgs = state["messages"]
    if not msgs or not isinstance(msgs[0], SystemMessage):
        msgs = [SystemMessage(content=SYSTEM_PROMPT), *msgs]
    response = llm.invoke(msgs)
    return {"messages": [response]}


def _route(state: AgentState):
    last = state["messages"][-1]
    tcs = getattr(last, "tool_calls", None) or []
    if not tcs:
        return END
    names = {tc["name"] for tc in tcs}
    if names & WRITE_TOOL_NAMES:
        return "write_tools"
    return "read_tools"


@lru_cache(maxsize=1)
def get_graph():
    conn = sqlite3.connect(str(CHECKPOINT_DB), check_same_thread=False)
    checkpointer = SqliteSaver(conn)

    graph = StateGraph(AgentState)
    graph.add_node("llm", _llm_node)
    graph.add_node("read_tools", ToolNode(READ_TOOLS))
    graph.add_node("write_tools", ToolNode(WRITE_TOOLS))
    graph.add_edge(START, "llm")
    graph.add_conditional_edges(
        "llm",
        _route,
        {"read_tools": "read_tools", "write_tools": "write_tools", END: END},
    )
    graph.add_edge("read_tools", "llm")
    graph.add_edge("write_tools", "llm")
    return graph.compile(
        checkpointer=checkpointer,
        interrupt_before=["write_tools"],
    )
