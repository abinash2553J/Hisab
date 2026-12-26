import re
from decimal import Decimal, InvalidOperation

ROUNDING_TOLERANCE = Decimal("1")

_GRAND_TOTAL_RE = re.compile(
    r"^\s*(net\s+|total\s+|final\s+|grand\s+)?(amount\s+)?(payable|due|bill\s+amount|grand\s+total)\b",
    re.IGNORECASE,
)
_SUBTOTAL_RE = re.compile(
    r"\b(sub\s*-?\s*total|total\s+current\s+(charges?|bill|demand)|net\s+current\s+demand|current\s+month\s+total|gross\s+(amount|bill|total))\b",
    re.IGNORECASE,
)
_PAYMENT_RE = re.compile(
    r"\b(payments?\s+(received|made|credited)|last\s+payment|amount\s+paid|paid\s+amount|advance\s+paid)\b",
    re.IGNORECASE,
)
_DISCOUNT_RE = re.compile(
    r"\b(rebate|discount|subsidy|cashback|waiver|incentive|concession|solar\s+export\s+credit)\b",
    re.IGNORECASE,
)
_ADJUSTMENT_RE = re.compile(
    r"\b(adjustment|round(ing)?\s*(off)?|credit\s+note|debit\s+note)\b",
    re.IGNORECASE,
)
_CREDIT_HINT_RE = re.compile(r"\b(credit|less|deduct|refund)\b", re.IGNORECASE)
_BALANCE_RE = re.compile(
    r"\b(previous\s+(balance|arrears?|due)|arrears?(\s+b/?f)?|opening\s+balance|outstanding\s+balance|balance\s+b/?f)\b",
    re.IGNORECASE,
)
_TAX_RE = re.compile(
    r"\b(tax|gst|cgst|sgst|igst|electricity\s+duty|duty|cess|vat)\b",
    re.IGNORECASE,
)


def to_decimal(value) -> Decimal | None:
    if value is None or isinstance(value, bool) or value == "":
        return None
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "").replace("₹", "").strip()
        if not cleaned:
            return None
        value = cleaned
    try:
        dec = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    return dec if dec.is_finite() else None


def _num_out(dec: Decimal | None) -> int | float | None:
    if dec is None:
        return None
    return int(dec) if dec == dec.to_integral_value() else float(dec)


def classify_charge(description: str | None, kind: str | None) -> str:
    desc = (description or "").strip()
    k = (kind or "").strip().lower()

    if k == "grand_total" or _GRAND_TOTAL_RE.search(desc):
        return "grand_total"
    if k == "subtotal" or _SUBTOTAL_RE.search(desc):
        return "subtotal"
    if k == "payment" or _PAYMENT_RE.search(desc):
        return "payment"
    if k in ("discount", "rebate", "credit") or _DISCOUNT_RE.search(desc):
        return "discount"
    if k == "adjustment" or _ADJUSTMENT_RE.search(desc):
        return "adjustment"
    if k == "balance" or _BALANCE_RE.search(desc):
        return "previous_balance"
    if k == "tax" or _TAX_RE.search(desc):
        return "tax"
    return "additive"


def _signed_amount(category: str, raw: Decimal, description: str | None) -> Decimal:
    if category in ("payment", "discount"):
        return -abs(raw)
    if category == "adjustment":
        if raw < 0:
            return raw
        if _CREDIT_HINT_RE.search(description or ""):
            return -raw
        return raw
    return raw


def _insufficient(printed_dec: Decimal | None, reason: str) -> dict:
    return {
        "verification": "INSUFFICIENT_DATA",
        "status": "unknown",
        "printed_total": _num_out(printed_dec),
        "calculated_total": None,
        "difference": None,
        "excluded_lines": [],
        "breakdown": {},
        "explanation": reason,
    }


def _fallback_lines_from_bill(bill: dict) -> list[dict]:
    has_primary = (
        to_decimal(bill.get("energy_charges")) is not None
        or to_decimal(bill.get("fixed_charges")) is not None
    )
    if not has_primary:
        return []
    mapping = (
        ("Energy charges", bill.get("energy_charges"), "usage"),
        ("Fixed charges", bill.get("fixed_charges"), "basic"),
        ("Taxes", bill.get("taxes"), "tax"),
        ("Previous balance", bill.get("previous_balance"), "balance"),
        ("Payments received", bill.get("payments_received"), "payment"),
        ("Discounts", bill.get("discounts"), "discount"),
        ("Adjustments", bill.get("adjustments"), "adjustment"),
    )
    rows = []
    for label, val, kind in mapping:
        if val is not None and val != "":
            rows.append({"description": label, "amount": val, "kind": kind})
    return rows


def verify_bill(
    charges_or_bill: list | dict | None,
    printed_total=None,
    tolerance: Decimal = ROUNDING_TOLERANCE,
) -> dict:
    if isinstance(charges_or_bill, dict):
        bill = charges_or_bill
        if printed_total is None:
            printed_total = bill.get("total_amount")
        charges = bill.get("charges")
        if not charges:
            charges = _fallback_lines_from_bill(bill)
    else:
        bill = None
        charges = charges_or_bill

    printed_dec = to_decimal(printed_total)
    if printed_dec is None:
        return _insufficient(None, "Printed total is missing.")
    if not charges or not isinstance(charges, list):
        return _insufficient(printed_dec, "No itemised charges available to verify the total.")

    parsed = []
    for item in charges:
        if not isinstance(item, dict):
            return _insufficient(printed_dec, "Malformed charge entry.")
        desc = str(item.get("description") or "").strip()
        cat = classify_charge(desc, item.get("kind"))
        amt = to_decimal(item.get("amount"))
        if amt is None:
            if cat in ("grand_total", "subtotal"):
                continue
            return _insufficient(printed_dec, "One or more charge amounts are missing.")
        parsed.append({"description": desc or cat, "category": cat, "raw": amt})

    excluded = []
    subtotals = []
    components = []
    for row in parsed:
        if row["category"] == "grand_total":
            excluded.append({"description": row["description"], "reason": "grand_total"})
        elif row["category"] == "subtotal":
            subtotals.append(row)
        else:
            components.append(row)

    has_base_components = any(r["category"] in ("additive", "tax") for r in components)
    active_rows = list(components)
    if subtotals:
        if has_base_components:
            for st in subtotals:
                excluded.append(
                    {"description": st["description"], "reason": "subtotal_covered_by_lines"}
                )
        else:
            # Only use the single last subtotal if no additive/tax lines were extracted.
            for st in subtotals[:-1]:
                excluded.append({"description": st["description"], "reason": "duplicate_subtotal"})
            active_rows.append(subtotals[-1])

    if not active_rows:
        return _insufficient(printed_dec, "No additive charge components found.")

    buckets = {
        "additive": Decimal("0"),
        "tax": Decimal("0"),
        "subtotal": Decimal("0"),
        "previous_balance": Decimal("0"),
        "payment": Decimal("0"),
        "discount": Decimal("0"),
        "adjustment": Decimal("0"),
    }
    calculated = Decimal("0")
    for row in active_rows:
        signed = _signed_amount(row["category"], row["raw"], row["description"])
        buckets[row["category"]] += signed
        calculated += signed

    diff = calculated - printed_dec
    matched = abs(diff) <= tolerance
    verification = "MATCH" if matched else "MISMATCH"
    status = "match" if matched else "mismatch"
    if matched:
        explanation = (
            "Charges match the printed total."
            if diff == 0
            else f"Charges match the printed total within ₹{_num_out(abs(diff))} rounding."
        )
    else:
        direction = "more" if diff > 0 else "less"
        explanation = (
            f"Itemised lines sum to ₹{_num_out(calculated)}, which is "
            f"₹{_num_out(abs(diff))} {direction} than the printed total of ₹{_num_out(printed_dec)}."
        )

    return {
        "verification": verification,
        "status": status,
        "printed_total": _num_out(printed_dec),
        "calculated_total": _num_out(calculated),
        "difference": _num_out(diff),
        "excluded_lines": excluded,
        "breakdown": {k: _num_out(v) for k, v in buckets.items() if v != 0},
        "explanation": explanation,
    }
