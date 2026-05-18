# Candidate AI Tool Usage Log

**Tool used throughout:** Claude Code (Opus 4.7)

---

### Prompt 1 — Initial scaffold
**Context:** Bootstrap the whole project.
**Prompt:**
```
i need to build an ai agent that finds revenue leakage in billing data.
must be stateful so user can reference previous messages. use langgraph.
router logic — llm decides which tool to call. tools: load_plan,
query_invoices, fx_convert, propose_make_good_invoice, propose_credit_memo,
propose_plan_amendment, apply, rollback. deterministic calculations for
critical actions. llm via openrouter (OPENROUTER_API_KEY,
OPENROUTER_CHAT_MODEL in .env). backend fastapi, frontend vite + react.
```
**Result:** Asked clarifying questions (project location, data source, state persistence, sandbox storage), then scaffolded backend + frontend with LangGraph router, 8 tools, SqliteSaver checkpointer, FastAPI endpoints, and a React chat UI.

---

### Prompt 2 — Fix OpenRouter credit error
**Context:** First chat request failed with `402: requested 65535 tokens, can only afford 14121`.
**Prompt:** Pasted the stack trace.
**Result:** Capped `max_tokens=2048` on `ChatOpenAI`.

---

### Prompt 3 — Add Human-in-the-Loop
**Context:** Spec requires human approval before sandbox writes.
**Prompt:**
```
forgot to mention we need hitl. for actions that write to sandbox we
need human approval.
```
**Result:** Split tools into `READ_TOOLS` / `WRITE_TOOLS`, compiled graph with `interrupt_before=["write_tools"]`, added `decision: approve|deny` to `/chat`, deny path injects a synthetic `ToolMessage` via `update_state(as_node=...)` so the LLM re-drafts. Frontend got an Approval card with Approve / Deny + reason field.

---

### Prompt 4 — Fix model refusing redraft
**Context:** After denying an apply, the model said "I cannot propose a *corrected* credit memo".
**Prompt:** Pasted the bad reply.
**Result:** Tightened the system prompt — explicit rule that denials are correction requests and words like "corrected/revised/fixed" mean "draft a new one with the adjustment".

---

### Prompt 5 — Test flow design
**Context:** Needed a script that exercises every architectural pillar.
**Prompt:**
```
give a prompt flow to test it (routing, fx, draft, approve, deny,
rollback, statefulness)
```
**Result:** A 10-step flow on plan C-1010 covering: leakage detection, draft, deny-then-redraft, approve, gated rollback, second draft type (plan amendment), and cross-turn `action_id` recall.

---


## Reflection

- Claude Code was effective at end-to-end scaffolding once the architectural choices (LangGraph, OpenRouter, FastAPI, Vite) were stated up front. The clarifying-questions step at the start prevented the usual "wrong defaults" rework.
- Two real bugs needed iteration: the OpenRouter `max_tokens` default, and a prompt-engineering issue around denial handling. Both were one-prompt fixes once the failure was pasted.
- Splitting work into "read tools / write tools" was an architectural decision I asked the assistant to make explicit so HITL could attach cleanly via `interrupt_before` — the resulting design is small and symmetric (approve and deny use the same resume primitive).
