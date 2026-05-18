import json
from functools import lru_cache
from .config import DATA_DIR


def _load(name: str):
    with open(DATA_DIR / name, "r") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def billing_plans():
    return _load("billing_plans.json")


@lru_cache(maxsize=1)
def invoices():
    return _load("invoices.json")


@lru_cache(maxsize=1)
def credit_memos():
    return _load("credit_memos.json")


@lru_cache(maxsize=1)
def exchange_rates():
    return _load("exchange_rates.json")


def find_plan(plan_id: str):
    for p in billing_plans():
        if p["plan_id"].lower() == plan_id.lower():
            return p
    return None


def find_invoice(invoice_id: str):
    for inv in invoices():
        if inv["invoice_id"].lower() == invoice_id.lower():
            return inv
    return None
