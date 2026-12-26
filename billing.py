import re
from datetime import date, datetime
from decimal import Decimal

from services.bill_calculator import classify_charge, to_decimal, verify_bill


def parse_unambiguous_date(due: str | None) -> date | None:
    if not isinstance(due, str):
        return None
    cleaned = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", due.strip(), flags=re.IGNORECASE)
    if not cleaned:
        return None
    for fmt in ("%d %B %Y", "%d %b %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            pass
    return None


def days_left(due: str | None, today: date) -> int | None:
    parsed = parse_unambiguous_date(due)
    return (parsed - today).days if parsed is not None else None


def check_total(charges: list | dict | None, total=None) -> dict:
    res = verify_bill(charges, total)
    diff = to_decimal(res["difference"]) if res["difference"] is not None else None
    return {"status": res["status"], "difference": diff}


def _change(previous, current) -> dict:
    p, c = to_decimal(previous), to_decimal(current)
    change = c - p if p is not None and c is not None else None
    percent = None
    if change is not None and p != 0:
        percent = (change / abs(p) * 100).quantize(Decimal("0.1"))
    return {"previous": p, "current": c, "change": change, "percent": percent}


def _charges_by_name(charges) -> dict:
    out = {}
    for ch in charges or []:
        if not isinstance(ch, dict):
            continue
        label = str(ch.get("description") or "").strip()
        if not label:
            continue
        amt = to_decimal(ch.get("amount"))
        key = label.lower()
        if key in out:
            prev = out[key]["amount"]
            out[key]["amount"] = None if prev is None or amt is None else prev + amt
        else:
            out[key] = {"label": label, "amount": amt}
    return out


def compare_bills(previous: dict, current: dict) -> dict:
    prev_c = _charges_by_name(previous.get("charges"))
    cur_c = _charges_by_name(current.get("charges"))
    charges = []
    for key, cur in cur_c.items():
        if key in prev_c:
            row = _change(prev_c[key]["amount"], cur["amount"])
            status = "same" if row["change"] == 0 else "changed"
        else:
            row = {"previous": None, "current": cur["amount"], "change": None, "percent": None}
            status = "new"
        charges.append({"name": cur["label"], "status": status, **row})
    for key, prev in prev_c.items():
        if key not in cur_c:
            charges.append(
                {"name": prev["label"], "status": "gone", "previous": prev["amount"],
                 "current": None, "change": None, "percent": None}
            )
    pp = str(previous.get("provider") or "").strip().lower()
    cp = str(current.get("provider") or "").strip().lower()
    return {
        "provider_differs": bool(pp and cp and pp != cp),
        "total": _change(previous.get("total_amount"), current.get("total_amount")),
        "units": _change(previous.get("units_kwh"), current.get("units_kwh")),
        "charges": charges,
    }
