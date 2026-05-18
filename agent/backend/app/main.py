from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from pydantic import BaseModel

from .agent import get_graph
from .config import SANDBOX_DIR

app = FastAPI(title="Revenue Leakage Agent")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: Optional[str] = None
    thread_id: Optional[str] = None
    decision: Optional[Literal["approve", "deny"]] = None
    deny_reason: Optional[str] = None


class ToolCallDTO(BaseModel):
    name: str
    args: dict
    id: str


class MessageDTO(BaseModel):
    role: str
    content: str
    tool_calls: list[ToolCallDTO] = []
    tool_call_id: Optional[str] = None
    name: Optional[str] = None


class PendingApprovalDTO(BaseModel):
    tool_calls: list[ToolCallDTO]


class ChatResponse(BaseModel):
    thread_id: str
    messages: list[MessageDTO]
    pending_approval: Optional[PendingApprovalDTO] = None


def _serialize(msg: Any) -> Optional[MessageDTO]:
    if isinstance(msg, HumanMessage):
        return MessageDTO(role="user", content=str(msg.content))
    if isinstance(msg, AIMessage):
        tcs = [
            ToolCallDTO(name=tc["name"], args=tc.get("args", {}), id=tc.get("id", ""))
            for tc in (msg.tool_calls or [])
        ]
        return MessageDTO(role="assistant", content=str(msg.content or ""), tool_calls=tcs)
    if isinstance(msg, ToolMessage):
        return MessageDTO(
            role="tool",
            content=str(msg.content),
            tool_call_id=msg.tool_call_id,
            name=msg.name,
        )
    return None


def _pending_approval(state) -> Optional[PendingApprovalDTO]:
    """If the graph is paused before write_tools, surface the queued tool
    calls so the human can approve or deny."""
    if not state or not state.next or "write_tools" not in state.next:
        return None
    msgs = state.values.get("messages", [])
    if not msgs or not isinstance(msgs[-1], AIMessage):
        return None
    write_calls = [
        ToolCallDTO(name=tc["name"], args=tc.get("args", {}), id=tc.get("id", ""))
        for tc in (msgs[-1].tool_calls or [])
        if tc["name"] in {"apply", "rollback"}
    ]
    return PendingApprovalDTO(tool_calls=write_calls) if write_calls else None


def _build_response(thread_id: str, state) -> ChatResponse:
    msgs = [m for m in (_serialize(m) for m in state.values.get("messages", [])) if m]
    return ChatResponse(
        thread_id=thread_id,
        messages=msgs,
        pending_approval=_pending_approval(state),
    )


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest) -> ChatResponse:
    thread_id = req.thread_id or uuid.uuid4().hex
    graph = get_graph()
    cfg = {"configurable": {"thread_id": thread_id}}

    if req.decision is not None:
        state = graph.get_state(cfg)
        if not state or "write_tools" not in (state.next or ()):
            raise HTTPException(400, "no pending write to approve/deny on this thread")
        last = state.values["messages"][-1]
        if not isinstance(last, AIMessage) or not last.tool_calls:
            raise HTTPException(400, "no tool calls on the last message")

        if req.decision == "deny":
            reason = req.deny_reason or "User denied this action."
            denial_msgs = [
                ToolMessage(
                    content=f"DENIED by user: {reason}",
                    tool_call_id=tc["id"],
                    name=tc["name"],
                )
                for tc in last.tool_calls
                if tc["name"] in {"apply", "rollback"}
            ]
            graph.update_state(cfg, {"messages": denial_msgs}, as_node="write_tools")

        graph.invoke(None, cfg)
    else:
        if not req.message:
            raise HTTPException(400, "message is required when no decision is given")
        graph.invoke({"messages": [HumanMessage(content=req.message)]}, cfg)

    return _build_response(thread_id, graph.get_state(cfg))


@app.get("/threads/{thread_id}", response_model=ChatResponse)
def get_thread(thread_id: str) -> ChatResponse:
    graph = get_graph()
    cfg = {"configurable": {"thread_id": thread_id}}
    state = graph.get_state(cfg)
    if not state or not state.values:
        raise HTTPException(404, "thread not found")
    return _build_response(thread_id, state)


def _read_dir(d: Path) -> list[dict]:
    if not d.exists():
        return []
    out = []
    for p in sorted(d.glob("*.json")):
        try:
            out.append(json.loads(p.read_text()))
        except Exception:
            pass
    return out


@app.get("/sandbox")
def sandbox_state() -> dict:
    audit_path = SANDBOX_DIR / "audit_log.json"
    audit = json.loads(audit_path.read_text()) if audit_path.exists() else []
    return {
        "pending": _read_dir(SANDBOX_DIR / "pending"),
        "applied": _read_dir(SANDBOX_DIR / "applied"),
        "audit_log": audit,
    }


@app.get("/health")
def health():
    return {"ok": True}
