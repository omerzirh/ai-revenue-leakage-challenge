"""
Deterministic tool implementations for the revenue-leakage agent.

Each tool returns plain JSON-serializable data so the LLM can reason about
the result. Calculations (FX conversion, draft IDs, audit logging) are done
in code, not by the model.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from langchain_core.tools import tool

from . import data
from .config import SANDBOX_DIR

PENDING_DIR = SANDBOX_DIR / "pending"
APPLIED_DIR = SANDBOX_DIR / "applied"
AUDIT_LOG = SANDBOX_DIR / "audit_log.json"


def _now() -> str:
    return datetime.utcnow().isoformat() + "Z"


def _audit(entry: dict) -> None:
    log: list = []
    if AUDIT_LOG.exists():
        try:
            log = json.loads(AUDIT_LOG.read_text())
        except Exception:
            log = []
    log.append({"at": _now(), **entry})
    AUDIT_LOG.write_text(json.dumps(log, indent=2))


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


def _save_pending(draft: dict) -> dict:
    path = PENDING_DIR / f"{draft['action_id']}.json"
    path.write_text(json.dumps(draft, indent=2))
    return draft


def _read_pending(action_id: str) -> Optional[dict]:
    path = PENDING_DIR / f"{action_id}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text())


def _read_applied(action_id: str) -> Optional[dict]:
    path = APPLIED_DIR / f"{action_id}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text())


# ---------- READ TOOLS ----------

@tool
def load_plan(plan_id: str) -> dict:
    """Load a billing plan by plan_id. Returns the full plan record
    (customer, total_value, currency, cadence, start_date, entitlements,
    notes, and any amendment links)."""
    plan = data.find_plan(plan_id)
    if not plan:
        return {"error": f"plan_id '{plan_id}' not found"}
    return plan


@tool
def query_invoices(
    plan_id: Optional[str] = None,
    customer_name: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    status: Optional[str] = None,
    currency: Optional[str] = None,
) -> dict:
    """Filter invoices. All filters are optional and combined with AND.
    Dates are inclusive ISO YYYY-MM-DD strings matched against issue_date.
    Returns {"count": N, "invoices": [...]}."""
    results = []
    for inv in data.invoices():
        if plan_id and inv.get("plan_id", "").lower() != plan_id.lower():
            continue
        if customer_name and customer_name.lower() not in inv.get("customer_name", "").lower():
            continue
        if status and inv.get("status", "").lower() != status.lower():
            continue
        if currency and inv.get("currency", "").upper() != currency.upper():
            continue
        if start_date and inv.get("issue_date", "") < start_date:
            continue
        if end_date and inv.get("issue_date", "") > end_date:
            continue
        results.append(inv)
    return {"count": len(results), "invoices": results}


@tool
def fx_convert(amount: float, from_ccy: str, to_ccy: str, on_date: str) -> dict:
    """Deterministic FX conversion using exchange_rates.json.
    Picks the rate dated on_date if available, otherwise the most recent
    rate on or before on_date for the (from_ccy, to_ccy) pair. Returns
    {converted, rate, rate_date} or {error}. Same-currency conversion is
    1:1."""
    if from_ccy.upper() == to_ccy.upper():
        return {"converted": round(amount, 2), "rate": 1.0, "rate_date": on_date}

    candidates = [
        r for r in data.exchange_rates()
        if r["from_currency"].upper() == from_ccy.upper()
        and r["to_currency"].upper() == to_ccy.upper()
        and r["date"] <= on_date
    ]
    if not candidates:
        return {"error": f"no FX rate for {from_ccy}->{to_ccy} on or before {on_date}"}
    chosen = max(candidates, key=lambda r: r["date"])
    converted = round(amount * chosen["rate"], 2)
    return {"converted": converted, "rate": chosen["rate"], "rate_date": chosen["date"]}


# ---------- PROPOSE (DRAFT) TOOLS ----------

@tool
def propose_make_good_invoice(plan_id: str, amount: float, reason: str, currency: str = "USD") -> dict:
    """Draft a new make-good invoice to recover missed/underbilled revenue.
    Does NOT write to the sandbox until apply() is called. Returns the draft
    with an action_id the user can approve."""
    plan = data.find_plan(plan_id)
    if not plan:
        return {"error": f"plan_id '{plan_id}' not found"}
    draft = {
        "action_id": _new_id("ACT"),
        "action_type": "make_good_invoice",
        "status": "pending",
        "created_at": _now(),
        "payload": {
            "invoice_id": _new_id("INV-MG"),
            "plan_id": plan_id,
            "customer_name": plan["customer_name"],
            "amount_invoiced": round(amount, 2),
            "currency": currency,
            "reason": reason,
            "issue_date": datetime.utcnow().date().isoformat(),
        },
    }
    return _save_pending(draft)


@tool
def propose_credit_memo(invoice_id: str, amount: float, reason: str, currency: str = "USD") -> dict:
    """Draft a credit memo (negative invoice) against an existing invoice.
    Does NOT write to the sandbox until apply() is called."""
    inv = data.find_invoice(invoice_id)
    if not inv:
        return {"error": f"invoice_id '{invoice_id}' not found"}
    draft = {
        "action_id": _new_id("ACT"),
        "action_type": "credit_memo",
        "status": "pending",
        "created_at": _now(),
        "payload": {
            "memo_id": _new_id("M"),
            "invoice_id": invoice_id,
            "plan_id": inv["plan_id"],
            "amount": round(amount, 2),
            "currency": currency,
            "reason": reason,
            "issue_date": datetime.utcnow().date().isoformat(),
        },
    }
    return _save_pending(draft)


@tool
def propose_plan_amendment(plan_id: str, change_set: dict) -> dict:
    """Draft an amendment to a billing plan. change_set is a dict of fields
    to update (e.g. {"total_value": 100000, "entitlements": [...]}).
    Does NOT write to the sandbox until apply() is called."""
    plan = data.find_plan(plan_id)
    if not plan:
        return {"error": f"plan_id '{plan_id}' not found"}
    draft = {
        "action_id": _new_id("ACT"),
        "action_type": "plan_amendment",
        "status": "pending",
        "created_at": _now(),
        "payload": {
            "amendment_id": _new_id("AMD"),
            "plan_id": plan_id,
            "previous": {k: plan.get(k) for k in change_set.keys()},
            "change_set": change_set,
            "effective_date": datetime.utcnow().date().isoformat(),
        },
    }
    return _save_pending(draft)


# ---------- COMMIT / UNDO ----------

@tool
def apply(action_id: str) -> dict:
    """Commit a previously proposed action (by action_id) to the sandbox.
    Moves the draft from /sandbox/pending to /sandbox/applied and writes an
    audit log entry. Always confirm with the user before calling."""
    draft = _read_pending(action_id)
    if not draft:
        return {"error": f"no pending action with id '{action_id}'"}
    draft["status"] = "applied"
    draft["applied_at"] = _now()
    (APPLIED_DIR / f"{action_id}.json").write_text(json.dumps(draft, indent=2))
    (PENDING_DIR / f"{action_id}.json").unlink(missing_ok=True)
    _audit({"event": "apply", "action_id": action_id, "action_type": draft["action_type"]})
    return {"ok": True, "action_id": action_id, "applied": draft}


@tool
def rollback(action_id: str) -> dict:
    """Undo a previously applied action. Marks it rolled-back in the sandbox
    and writes an audit log entry. The original applied record is preserved
    for traceability."""
    applied = _read_applied(action_id)
    if not applied:
        return {"error": f"no applied action with id '{action_id}'"}
    if applied.get("status") == "rolled_back":
        return {"error": f"action '{action_id}' already rolled back"}
    applied["status"] = "rolled_back"
    applied["rolled_back_at"] = _now()
    (APPLIED_DIR / f"{action_id}.json").write_text(json.dumps(applied, indent=2))
    _audit({"event": "rollback", "action_id": action_id, "action_type": applied["action_type"]})
    return {"ok": True, "action_id": action_id, "rolled_back": applied}


READ_TOOLS = [
    load_plan,
    query_invoices,
    fx_convert,
    propose_make_good_invoice,
    propose_credit_memo,
    propose_plan_amendment,
]
WRITE_TOOLS = [apply, rollback]
WRITE_TOOL_NAMES = {t.name for t in WRITE_TOOLS}
ALL_TOOLS = READ_TOOLS + WRITE_TOOLS
