import re
from decimal import Decimal, InvalidOperation

ROUNDING_TOLERANCE = Decimal("1")

_GRAND_TOTAL_RE = re.compile(
    r"^\s*(net\s+|total\s+|final\s+|grand\s+)?(amount\s+)?(payable|due|bill\s+amount|grand\s+total)\b",
    re.IGNORECASE,
)
_SUBTOTAL_PRE_TAX_RE = re.compile(
    r"(\bpre[-\s]?tax\s+sub\s*-?\s*total\b"
    r"|\bsub\s*-?\s*total\s*\(?\s*(excl(\.|uding)?|before|without)\s+(tax(es)?|duty|duties|gst)\b"
    r"|\btaxable\s+(amount|value|sub\s*-?\s*total)\b"
    r"|\bcharges?\s+before\s+(tax(es)?|duty)\b)",
    re.IGNORECASE,
)
_SUBTOTAL_TAX_INCL_RE = re.compile(
    r"(\btax[-\s]?inclusive\s+sub\s*-?\s*total\b"
    r"|\b(sub\s*-?\s*total|total\s+current\s+charges?|current\s+month\s+total)\s*\(?\s*(incl(\.|uding)?|with|after)\s+(tax(es)?|duty|duties|gst)\b)",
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

SUBTOTAL_CATEGORIES = ("subtotal", "subtotal_pre_tax", "subtotal_tax_inclusive")

ALLOWED_CHARGE_KINDS = frozenset(
    {
        "basic",
        "usage",
        "tax",
        "extra",
        "credit",
        "subtotal",
        "subtotal_pre_tax",
        "pre_tax_subtotal",
        "subtotal_tax_inclusive",
        "tax_inclusive_subtotal",
        "grand_total",
        "balance",
        "payment",
        "discount",
        "rebate",
        "adjustment",
    }
)

_LETTER_RE = re.compile(r"[A-Za-z\u0900-\u0DFF]")
_PLACEHOLDER_DESC = frozenset(
    {"unknown", "n/a", "na", "none", "null", "unclassified", "ambiguous", "tbd"}
)


def has_usable_description(description: str | None) -> bool:
    desc = (description or "").strip()
    if not desc or desc.lower() in _PLACEHOLDER_DESC:
        return False
    return bool(_LETTER_RE.search(desc))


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

    if k and k not in ALLOWED_CHARGE_KINDS:
        return "unclassified"

    usable_desc = has_usable_description(desc)
    if not usable_desc and not k:
        return "unclassified"

    # Reject descriptions that combine contradictory structural roles (e.g. subtotal + rebate/payment)
    if usable_desc and _SUBTOTAL_RE.search(desc) and (_DISCOUNT_RE.search(desc) or _PAYMENT_RE.search(desc)):
        return "unclassified"

    if k == "grand_total" or (usable_desc and _GRAND_TOTAL_RE.search(desc)):
        return "grand_total"
    if k in ("subtotal_pre_tax", "pre_tax_subtotal") or (usable_desc and _SUBTOTAL_PRE_TAX_RE.search(desc)):
        return "subtotal_pre_tax"
    if k in ("subtotal_tax_inclusive", "tax_inclusive_subtotal") or (
        usable_desc and _SUBTOTAL_TAX_INCL_RE.search(desc)
    ):
        return "subtotal_tax_inclusive"
    if k == "subtotal" or (usable_desc and _SUBTOTAL_RE.search(desc)):
        return "subtotal"
    if k == "payment" or (usable_desc and _PAYMENT_RE.search(desc)):
        return "payment"
    if k in ("discount", "rebate", "credit") or (usable_desc and _DISCOUNT_RE.search(desc)):
        return "discount"
    if k == "adjustment" or (usable_desc and _ADJUSTMENT_RE.search(desc)):
        return "adjustment"
    if k == "balance" or (usable_desc and _BALANCE_RE.search(desc)):
        return "previous_balance"
    if k == "tax" or (usable_desc and _TAX_RE.search(desc)):
        return "tax"
    if k in ("basic", "usage", "extra") or usable_desc:
        return "additive"
    return "unclassified"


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


def _insufficient(
    printed_dec: Decimal | None,
    reason: str,
    excluded: list[dict] | None = None,
) -> dict:
    return {
        "verification": "INSUFFICIENT_DATA",
        "status": "unknown",
        "printed_total": _num_out(printed_dec),
        "calculated_total": None,
        "difference": None,
        "excluded_lines": list(excluded or []),
        "used_charge_indices": [],
        "used_fields": [],
        "source": "none",
        "breakdown": {},
        "explanation": reason,
    }


def _fallback_lines_from_bill(bill: dict) -> tuple[list[dict], list[str]]:
    has_primary = (
        to_decimal(bill.get("energy_charges")) is not None
        or to_decimal(bill.get("fixed_charges")) is not None
    )
    if not has_primary:
        return [], []
    mapping = (
        ("energy_charges", "Energy charges", bill.get("energy_charges"), "usage"),
        ("fixed_charges", "Fixed charges", bill.get("fixed_charges"), "basic"),
        ("taxes", "Taxes", bill.get("taxes"), "tax"),
        ("previous_balance", "Previous balance", bill.get("previous_balance"), "balance"),
        ("payments_received", "Payments received", bill.get("payments_received"), "payment"),
        ("discounts", "Discounts", bill.get("discounts"), "discount"),
        ("adjustments", "Adjustments", bill.get("adjustments"), "adjustment"),
    )
    rows = []
    used_fields = []
    for field_name, label, val, kind in mapping:
        if val is not None and val != "":
            rows.append({"description": label, "amount": val, "kind": kind, "_field": field_name})
            used_fields.append(field_name)
    return rows, used_fields


def _structured_pre_tax_sum(bill: dict | None) -> Decimal | None:
    if not isinstance(bill, dict):
        return None
    ec = to_decimal(bill.get("energy_charges"))
    fc = to_decimal(bill.get("fixed_charges"))
    if ec is None and fc is None:
        return None
    return (ec or Decimal("0")) + (fc or Decimal("0"))


def _structured_tax_sum(bill: dict | None) -> Decimal | None:
    if not isinstance(bill, dict):
        return None
    return to_decimal(bill.get("taxes"))


def verify_bill(
    charges_or_bill: list | dict | None,
    printed_total=None,
    tolerance: Decimal = ROUNDING_TOLERANCE,
) -> dict:
    source_mode = "charges"
    fallback_fields: list[str] = []
    if isinstance(charges_or_bill, dict):
        bill = charges_or_bill
        if printed_total is None:
            printed_total = bill.get("total_amount")
        charges = bill.get("charges")
        if not charges:
            charges, fallback_fields = _fallback_lines_from_bill(bill)
            source_mode = "top_level" if charges else "none"
    else:
        bill = None
        charges = charges_or_bill

    printed_dec = to_decimal(printed_total)
    if printed_dec is None:
        return _insufficient(None, "Printed total is missing.")
    if not charges or not isinstance(charges, list):
        return _insufficient(printed_dec, "No itemised charges available to verify the total.")

    parsed = []
    unclassified_rows: list[dict] = []
    for idx, item in enumerate(charges):
        if not isinstance(item, dict):
            return _insufficient(printed_dec, "Malformed charge entry.")
        raw_desc = str(item.get("description") or "").strip()
        raw_kind = str(item.get("kind") or "").strip()
        cat = classify_charge(raw_desc, raw_kind)
        amt = to_decimal(item.get("amount"))
        if cat == "unclassified":
            row_label = raw_desc or f"row #{idx + 1}"
            reason = (
                f"unsupported_kind:{raw_kind.lower()}"
                if raw_kind and raw_kind.lower() not in ALLOWED_CHARGE_KINDS
                else "missing_or_ambiguous_classification"
            )
            unclassified_rows.append({"description": row_label, "reason": reason})
            continue
        if amt is None:
            if cat in ("grand_total", *SUBTOTAL_CATEGORIES):
                continue
            return _insufficient(printed_dec, "One or more charge amounts are missing.")
        parsed.append(
            {
                "index": idx,
                "field": item.get("_field"),
                "description": raw_desc or raw_kind.lower() or cat,
                "category": cat,
                "raw": amt,
            }
        )

    if unclassified_rows:
        names = ", ".join(r["description"] for r in unclassified_rows)
        return _insufficient(
            printed_dec,
            f"Cannot safely classify charge line(s) ({names}); description or supported kind is missing or ambiguous.",
            unclassified_rows,
        )

    excluded: list[dict] = []
    subtotals: list[dict] = []
    additive_rows: list[dict] = []
    tax_rows: list[dict] = []
    account_rows: list[dict] = []

    for row in parsed:
        cat = row["category"]
        if cat == "grand_total":
            excluded.append({"description": row["description"], "reason": "grand_total"})
        elif cat in SUBTOTAL_CATEGORIES:
            subtotals.append(row)
        elif cat == "additive":
            additive_rows.append(row)
        elif cat == "tax":
            tax_rows.append(row)
        else:
            account_rows.append(row)

    sum_additive = sum(
        (_signed_amount(r["category"], r["raw"], r["description"]) for r in additive_rows),
        Decimal("0"),
    )
    sum_tax = sum(
        (_signed_amount(r["category"], r["raw"], r["description"]) for r in tax_rows),
        Decimal("0"),
    )

    active_rows: list[dict] = []

    if additive_rows:
        # Base component lines exist; verify every subtotal reconciles with those lines rather than guessing.
        active_rows.extend(additive_rows)
        active_rows.extend(tax_rows)
        active_rows.extend(account_rows)
        for st in subtotals:
            st_cat = st["category"]
            st_val = st["raw"]
            matches_pre_tax = abs(st_val - sum_additive) <= tolerance
            matches_with_tax = bool(tax_rows) and abs(st_val - (sum_additive + sum_tax)) <= tolerance

            if st_cat == "subtotal_pre_tax":
                if matches_pre_tax:
                    excluded.append(
                        {"description": st["description"], "reason": "subtotal_covered_by_pre_tax_lines"}
                    )
                else:
                    return _insufficient(
                        printed_dec,
                        f"Pre-tax subtotal ({st['description']}) does not match extracted base charges.",
                        excluded,
                    )
            elif st_cat == "subtotal_tax_inclusive":
                if matches_with_tax or (not tax_rows and matches_pre_tax):
                    excluded.append(
                        {"description": st["description"], "reason": "subtotal_covered_by_lines"}
                    )
                else:
                    return _insufficient(
                        printed_dec,
                        f"Tax-inclusive subtotal ({st['description']}) does not match extracted charges and taxes.",
                        excluded,
                    )
            else:
                if matches_with_tax or matches_pre_tax:
                    excluded.append(
                        {"description": st["description"], "reason": "subtotal_covered_by_lines"}
                    )
                else:
                    return _insufficient(
                        printed_dec,
                        f"Subtotal ({st['description']}) does not match extracted component lines; some lines may be missing.",
                        excluded,
                    )
    elif subtotals:
        # No individual additive base lines were extracted; reconcile via unambiguous subtotal semantics.
        if len(subtotals) > 1:
            pre_subs = [s for s in subtotals if s["category"] == "subtotal_pre_tax"]
            inc_subs = [s for s in subtotals if s["category"] == "subtotal_tax_inclusive"]
            gen_subs = [s for s in subtotals if s["category"] == "subtotal"]
            if len(pre_subs) == 1 and len(inc_subs) == 1 and not gen_subs:
                pre_st, inc_st = pre_subs[0], inc_subs[0]
                if tax_rows:
                    if abs(inc_st["raw"] - (pre_st["raw"] + sum_tax)) <= tolerance:
                        excluded.append(
                            {
                                "description": inc_st["description"],
                                "reason": "tax_inclusive_subtotal_covered_by_pre_tax_and_tax",
                            }
                        )
                        active_rows.append(pre_st)
                        active_rows.extend(tax_rows)
                        active_rows.extend(account_rows)
                    else:
                        return _insufficient(
                            printed_dec,
                            "Pre-tax subtotal, tax lines, and tax-inclusive subtotal do not reconcile.",
                            excluded,
                        )
                else:
                    excluded.append(
                        {
                            "description": pre_st["description"],
                            "reason": "pre_tax_subtotal_covered_by_tax_inclusive_subtotal",
                        }
                    )
                    active_rows.append(inc_st)
                    active_rows.extend(account_rows)
            else:
                return _insufficient(
                    printed_dec,
                    "Multiple subtotal rows are present without unambiguous pre-tax vs tax-inclusive classification.",
                    excluded,
                )
        else:
            st = subtotals[0]
            st_cat = st["category"]
            if not tax_rows:
                active_rows.append(st)
                active_rows.extend(account_rows)
            elif st_cat == "subtotal_pre_tax":
                active_rows.append(st)
                active_rows.extend(tax_rows)
                active_rows.extend(account_rows)
            elif st_cat == "subtotal_tax_inclusive":
                active_rows.append(st)
                for tx in tax_rows:
                    excluded.append(
                        {"description": tx["description"], "reason": "tax_included_in_subtotal"}
                    )
                active_rows.extend(account_rows)
            else:
                # Generic unqualified subtotal + separate tax line(s): only resolve if structured bill fields prove relation.
                pre_sum = _structured_pre_tax_sum(bill)
                struct_tax = _structured_tax_sum(bill)
                if pre_sum is not None and abs(st["raw"] - pre_sum) <= tolerance:
                    active_rows.append(st)
                    active_rows.extend(tax_rows)
                    active_rows.extend(account_rows)
                elif (
                    pre_sum is not None
                    and struct_tax is not None
                    and abs(st["raw"] - (pre_sum + struct_tax)) <= tolerance
                ):
                    active_rows.append(st)
                    for tx in tax_rows:
                        excluded.append(
                            {"description": tx["description"], "reason": "tax_included_in_subtotal"}
                        )
                    active_rows.extend(account_rows)
                else:
                    return _insufficient(
                        printed_dec,
                        "Ambiguous relationship between subtotal and tax line: cannot determine whether subtotal already includes tax.",
                        excluded,
                    )
    else:
        # Neither additive lines nor subtotals exist (e.g., only tax or adjustment rows).
        return _insufficient(printed_dec, "No base charge or subtotal components found.", excluded)

    if not active_rows:
        return _insufficient(printed_dec, "No additive charge components found.", excluded)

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
    used_indices: list[int] = []
    used_fields: list[str] = []
    for row in active_rows:
        bucket_key = "subtotal" if row["category"] in SUBTOTAL_CATEGORIES else row["category"]
        signed = _signed_amount(row["category"], row["raw"], row["description"])
        buckets[bucket_key] += signed
        calculated += signed
        if source_mode == "charges":
            used_indices.append(row["index"])
        elif row.get("field"):
            used_fields.append(row["field"])

    diff = calculated - printed_dec
    matched = abs(diff) <= tolerance
    verification = "MATCH" if matched else "MISMATCH"
    status = "match" if matched else "mismatch"
    if matched:
        explanation = (
            "Extracted line items add up to the printed total."
            if diff == 0
            else f"Extracted line items add up to the printed total within ₹{_num_out(abs(diff))} rounding."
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
        "used_charge_indices": used_indices,
        "used_fields": used_fields if source_mode == "top_level" else fallback_fields,
        "source": source_mode,
        "breakdown": {k: _num_out(v) for k, v in buckets.items() if v != 0},
        "explanation": explanation,
    }
