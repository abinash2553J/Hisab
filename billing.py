import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation


def days_left(due: str | None, today: date) -> int | None:
    if not isinstance(due, str):
        return None
    due = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", due.strip(), flags=re.IGNORECASE)
    for fmt in ("%d %B %Y", "%d %b %Y"):
        try:
            return (datetime.strptime(due, fmt).date() - today).days
        except ValueError:
            pass
    return None


def _to_decimal(value) -> Decimal | None:
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        dec = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    return dec if dec.is_finite() else None


def check_total(charges: list | None, total) -> dict:
    total_dec = _to_decimal(total)
    if not charges or total_dec is None:
        return {"status": "unknown", "difference": None}
    running = Decimal("0")
    for item in charges:
        if not isinstance(item, dict):
            return {"status": "unknown", "difference": None}
        amt = _to_decimal(item.get("amount"))
        if amt is None:
            return {"status": "unknown", "difference": None}
        running += amt
    diff = running - total_dec
    status = "match" if abs(diff) <= Decimal("1") else "mismatch"
    return {"status": status, "difference": diff}
