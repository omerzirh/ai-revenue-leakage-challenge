# Revenue Leakage Agent

A stateful LangGraph agent that investigates billing-data discrepancies and
proposes/applies corrective actions in a writable sandbox. Routing is done
by the LLM (OpenRouter) which decides which tool to call each step;
calculations (FX, drafting, audit logging) are deterministic Python.

## Layout

```
agent/
├── backend/         FastAPI + LangGraph
│   └── app/
│       ├── agent.py     LangGraph router (StateGraph + SqliteSaver)
│       ├── tools.py     8 tools (load_plan, query_invoices, fx_convert, …)
│       ├── data.py      JSON loaders
│       ├── main.py      /chat /threads /sandbox endpoints
│       └── config.py
└── frontend/        Vite + React chat UI
../data/             Read-only billing data (provided)
../sandbox/          Drafts, applied actions, audit log
```

## Backend

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env       # fill in OPENROUTER_API_KEY, model
uvicorn app.main:app --reload --port 8000
```

Environment variables (loaded from `.env`):

| var | purpose |
|-----|---------|
| `OPENROUTER_API_KEY`    | OpenRouter key |
| `OPENROUTER_CHAT_MODEL` | e.g. `anthropic/claude-sonnet-4` |
| `OPENROUTER_BASE_URL`   | default `https://openrouter.ai/api/v1` |
| `DATA_DIR`              | default `../../data` |
| `SANDBOX_DIR`           | default `../../sandbox` |
| `CHECKPOINT_DB`         | LangGraph SQLite checkpoint file |

## Frontend

```bash
cd frontend
npm install
npm run dev
```

Vite proxies `/api/*` → `http://localhost:8000`. Open <http://localhost:5173>.

## How it works

- **Router** — `agent.py` builds a `StateGraph(MessagesState)` with two
  nodes: an `llm` node (`ChatOpenAI` pointed at OpenRouter, with the
  8 tools bound) and a `tools` node (`ToolNode`). Conditional edge:
  if the model emitted `tool_calls`, run them and loop back; otherwise
  end. This is the classic ReAct-style router — the LLM picks each tool.
- **State** — `SqliteSaver` checkpoints the full message list keyed by
  `thread_id`. The frontend stores `thread_id` in `localStorage`, so the
  user can reference earlier turns ("apply that draft", "the previous
  plan") and the model sees the full history.
- **Sandbox writes** — `propose_*` tools write a draft JSON to
  `sandbox/pending/{action_id}.json` and return it for human review.
  `apply(action_id)` moves the draft to `sandbox/applied/` and appends an
  `audit_log.json` entry. `rollback(action_id)` flips the applied record
  to `rolled_back` and logs that too.
- **Determinism** — FX conversion, draft IDs, timestamps, and audit
  logging are all in Python. The model never multiplies numbers itself.

## API

| route | method | purpose |
|-------|--------|---------|
| `/chat`               | POST | `{message, thread_id?}` → full message history |
| `/threads/{id}`       | GET  | resume an existing thread |
| `/sandbox`            | GET  | pending + applied + audit log |
| `/health`             | GET  | liveness |

## Example session

```
You:  Check plan C-1001 for any missing invoices.
Agent: [load_plan C-1001] [query_invoices plan_id=C-1001] …
       Plan expects ~8000 USD/mo from 2025-01. I see 11 of 12 invoices;
       December 2025 is missing. ~$8,000 USD in missed revenue.
You:  Propose a make-good for that.
Agent: [propose_make_good_invoice C-1001 8000 "Missing Dec 2025 billing"]
       Draft ACT-XXXX created. Apply?
You:  Yes apply it.
Agent: [apply ACT-XXXX] Done — see /sandbox/applied/.
```
