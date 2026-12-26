from decimal import Decimal

from services.bill_calculator import (
    ALLOWED_CHARGE_KINDS,
    classify_charge,
    has_usable_description,
    to_decimal,
)

TEXT_FIELDS = (
    "bill_number",
    "provider",
    "bill_date",
    "due_date",
    "billing_period",
    "billing_period_start",
    "billing_period_end",
)

NUMERIC_FIELDS = (
    "units_kwh",
    "previous_reading",
    "current_reading",
    "previous_units_kwh",
    "unit_rate",
    "energy_charges",
    "fixed_charges",
    "taxes",
    "late_fee",
    "discounts",
    "previous_balance",
    "payments_received",
    "adjustments",
    "total_amount",
)

ALL_SCALAR_FIELDS = TEXT_FIELDS + NUMERIC_FIELDS
CRITICAL_FIELDS = ("total_amount", "due_date", "bill_date")


def _clean_num(val) -> int | float | None:
    dec = to_decimal(val)
    if dec is None:
        return None
    return int(dec) if dec == dec.to_integral_value() else float(dec)


def normalize_bill(raw: dict | None) -> dict:
    src = dict(raw or {})
    out: dict = {}
    for k in TEXT_FIELDS:
        v = src.get(k)
        if v is None or isinstance(v, bool):
            out[k] = None
        else:
            s = str(v).strip()
            out[k] = s if s else None

    for k in NUMERIC_FIELDS:
        out[k] = _clean_num(src.get(k))

    raw_charges = src.get("charges")
    if isinstance(raw_charges, list):
        cleaned_charges = []
        for item in raw_charges:
            if not isinstance(item, dict):
                continue
            desc = str(item.get("description") or "").strip() or None
            amt = _clean_num(item.get("amount"))
            kind = str(item.get("kind") or "").strip().lower() or None
            if desc is None and amt is None:
                continue
            cleaned_charges.append({"description": desc, "amount": amt, "kind": kind})
        out["charges"] = cleaned_charges
    else:
        out["charges"] = []

    return out


def confidence_tier(value, score: float | int | None) -> str:
    if value is None or value == "":
        return "unknown"
    if score is None or isinstance(score, bool):
        return "unknown"
    try:
        c = float(score)
    except (TypeError, ValueError):
        return "unknown"
    if c >= 0.85:
        return "high"
    if c >= 0.60:
        return "review"
    return "low"


def _has_bbox(note: dict | None) -> bool:
    if not isinstance(note, dict):
        return False
    sources = note.get("sources")
    if not isinstance(sources, list) or not sources:
        return False
    s0 = sources[0] if isinstance(sources[0], dict) else {}
    return bool(s0.get("bbox_norm") or s0.get("region_norm"))


def _extract_note_info(value, note) -> dict:
    if not isinstance(note, dict):
        return {"tier": confidence_tier(value, None), "score": None, "has_source": False}
    score = note.get("confidence")
    tier = confidence_tier(value, score)
    num_score = float(score) if isinstance(score, (int, float)) and not isinstance(score, bool) else None
    return {"tier": tier, "score": num_score, "has_source": _has_bbox(note)}


def assess_confidence(bill: dict, annotations: dict | None) -> dict:
    notes = annotations if isinstance(annotations, dict) else {}
    fields = {}
    for k in ALL_SCALAR_FIELDS:
        fields[k] = _extract_note_info(bill.get(k), notes.get(k))

    charge_notes = notes.get("charges") if isinstance(notes.get("charges"), list) else []
    charges_conf = []
    for idx, ch in enumerate(bill.get("charges") or []):
        n = charge_notes[idx] if idx < len(charge_notes) and isinstance(charge_notes[idx], dict) else {}
        has_amt_sub = isinstance(n.get("amount"), dict)
        has_desc_sub = isinstance(n.get("description"), dict)
        has_kind_sub = isinstance(n.get("kind"), dict)
        amt_n = n.get("amount") if has_amt_sub else {}
        desc_n = n.get("description") if has_desc_sub else {}
        kind_n = n.get("kind") if has_kind_sub else {}
        row_score = (
            float(n["confidence"])
            if isinstance(n.get("confidence"), (int, float)) and not isinstance(n.get("confidence"), bool)
            else None
        )

        amt_score = (
            float(amt_n["confidence"])
            if isinstance(amt_n.get("confidence"), (int, float)) and not isinstance(amt_n.get("confidence"), bool)
            else row_score
        )
        desc_score = (
            float(desc_n["confidence"])
            if isinstance(desc_n.get("confidence"), (int, float)) and not isinstance(desc_n.get("confidence"), bool)
            else row_score
        )
        kind_score = (
            float(kind_n["confidence"])
            if isinstance(kind_n.get("confidence"), (int, float)) and not isinstance(kind_n.get("confidence"), bool)
            else row_score
        )

        usable_desc = has_usable_description(ch.get("description"))
        raw_kind = (ch.get("kind") or "").strip().lower()
        supported_kind = bool(raw_kind and raw_kind in ALLOWED_CHARGE_KINDS)

        # Classification signal confidence: requires confidence on whichever signal(s) establish the row's arithmetic role.
        if usable_desc:
            if has_kind_sub and supported_kind:
                role_score = (
                    min(desc_score, kind_score)
                    if (desc_score is not None and kind_score is not None)
                    else None
                )
            else:
                role_score = desc_score
            role_tier = confidence_tier(ch.get("description"), role_score)
        elif supported_kind:
            role_score = kind_score
            role_tier = confidence_tier(raw_kind, role_score)
        else:
            role_score = None
            role_tier = "unknown"

        amt_tier = confidence_tier(ch.get("amount"), amt_score)
        desc_tier = confidence_tier(ch.get("description"), desc_score) if usable_desc else "unknown"

        has_val = ch.get("amount") is not None or usable_desc or supported_kind
        needed_scores = [amt_score, role_score] if ch.get("amount") is not None else [role_score]
        if not has_val or any(s is None for s in needed_scores):
            min_score = min((s for s in needed_scores if s is not None), default=None)
            tier = "unknown"
        else:
            min_score = min(s for s in needed_scores if s is not None)
            tier = confidence_tier(
                ch.get("amount") if ch.get("amount") is not None else (ch.get("description") or raw_kind),
                min_score,
            )
        has_src = _has_bbox(amt_n) or _has_bbox(desc_n) or _has_bbox(kind_n) or _has_bbox(n)
        charges_conf.append(
            {
                "tier": tier,
                "score": min_score,
                "amount_tier": amt_tier,
                "description_tier": desc_tier,
                "classification_tier": role_tier,
                "has_source": has_src,
            }
        )

    attention = []
    for crit in CRITICAL_FIELDS:
        info = fields.get(crit, {})
        val = bill.get(crit)
        if val is not None and info.get("tier") in ("low", "review", "unknown"):
            tier_val = info["tier"]
            if tier_val == "low":
                msg = f"Low confidence on {crit.replace('_', ' ')}; verify against the printed bill."
            elif tier_val == "review":
                msg = f"Review recommended for {crit.replace('_', ' ')}."
            else:
                msg = f"Confidence unavailable for {crit.replace('_', ' ')}; review on the printed bill."
            attention.append(
                {
                    "field": crit,
                    "tier": tier_val,
                    "score": info.get("score"),
                    "message": msg,
                }
            )

    return {
        "fields": fields,
        "charges": charges_conf,
        "attention": attention,
    }


def evaluate_reconciliation(
    bill: dict,
    arithmetic: dict,
    confidence: dict | None,
    edited_fields: set[str] | None = None,
) -> dict:
    edited = edited_fields or set()
    conf = confidence or {}
    f_conf = conf.get("fields") or {}
    c_conf = conf.get("charges") or []

    ver = arithmetic.get("verification") or "INSUFFICIENT_DATA"
    if ver == "INSUFFICIENT_DATA":
        return {
            "arithmetic": arithmetic,
            "confidence_review": {
                "status": "INSUFFICIENT_DATA",
                "fields": [],
                "reason": arithmetic.get("explanation") or "Insufficient data to reconcile.",
            },
            "display_status": "INSUFFICIENT_DATA",
        }

    flagged: list[str] = []
    if "total_amount" not in edited:
        total_tier = (f_conf.get("total_amount") or {}).get("tier", "unknown")
        if total_tier != "high":
            flagged.append("total_amount")

    src = arithmetic.get("source")
    if src == "charges":
        charges = bill.get("charges") or []
        for idx in arithmetic.get("used_charge_indices") or []:
            info = c_conf[idx] if idx < len(c_conf) else {}
            ch = charges[idx] if idx < len(charges) else {}
            amt_tier = info.get("amount_tier", info.get("tier", "unknown"))
            role_tier = info.get("classification_tier", info.get("description_tier", "unknown"))
            if amt_tier != "high":
                flagged.append(f"charges.{idx}.amount")
            if role_tier != "high":
                label_key = "description" if has_usable_description(ch.get("description")) else "kind"
                flagged.append(f"charges.{idx}.{label_key}")
    elif src == "top_level":
        for fld in arithmetic.get("used_fields") or []:
            if fld in edited:
                continue
            tier = (f_conf.get(fld) or {}).get("tier", "unknown")
            if tier != "high":
                flagged.append(fld)

    if ver == "MISMATCH":
        return {
            "arithmetic": arithmetic,
            "confidence_review": {
                "status": "REVIEW_REQUIRED" if flagged else "HIGH_CONFIDENCE",
                "fields": flagged,
                "reason": (
                    "Arithmetic discrepancy detected, and one or more participating values also have low or unknown OCR confidence."
                    if flagged
                    else "All values used in the discrepancy check have high OCR confidence."
                ),
            },
            "display_status": "MISMATCH",
        }

    # ver == "MATCH"
    if flagged:
        return {
            "arithmetic": arithmetic,
            "confidence_review": {
                "status": "REVIEW_REQUIRED",
                "fields": flagged,
                "reason": "Extracted values add up, but one or more figures used in the calculation have low or unknown OCR confidence and need review on the source bill.",
            },
            "display_status": "REVIEW_REQUIRED",
        }

    return {
        "arithmetic": arithmetic,
        "confidence_review": {
            "status": "HIGH_CONFIDENCE",
            "fields": [],
            "reason": "Extracted line items add up within tolerance and all participating figures have high OCR confidence.",
        },
        "display_status": "ARITHMETIC_MATCH",
    }


def interpret_usage(bill: dict) -> dict:
    prev_r = to_decimal(bill.get("previous_reading"))
    curr_r = to_decimal(bill.get("current_reading"))
    reading_delta = None
    if prev_r is not None and curr_r is not None and curr_r >= prev_r:
        diff = curr_r - prev_r
        reading_delta = int(diff) if diff == diff.to_integral_value() else float(diff)

    units = to_decimal(bill.get("units_kwh"))
    prev_units = to_decimal(bill.get("previous_units_kwh"))
    usage_change = None
    usage_change_pct = None
    if units is not None and prev_units is not None:
        delta = units - prev_units
        usage_change = int(delta) if delta == delta.to_integral_value() else float(delta)
        if prev_units != 0:
            usage_change_pct = float((delta / abs(prev_units) * Decimal("100")).quantize(Decimal("0.1")))

    period_label = bill.get("billing_period")
    start, end = bill.get("billing_period_start"), bill.get("billing_period_end")
    if not period_label and start and end:
        period_label = f"{start} to {end}"

    return {
        "bill_date": bill.get("bill_date"),
        "billing_period": period_label,
        "billing_period_start": start,
        "billing_period_end": end,
        "units_kwh": bill.get("units_kwh"),
        "previous_reading": bill.get("previous_reading"),
        "current_reading": bill.get("current_reading"),
        "reading_delta": reading_delta,
        "previous_units_kwh": bill.get("previous_units_kwh"),
        "usage_change_kwh": usage_change,
        "usage_change_percent": usage_change_pct,
    }


def build_summary_segments(
    bill: dict,
    math: dict | None = None,
    confidence: dict | None = None,
) -> list[dict]:
    f_conf = (confidence or {}).get("fields") or {}
    out = [
        {
            "field": "provider",
            "text": f"This is your bill from {bill.get('provider') or 'your provider'}.",
        }
    ]

    total = bill.get("total_amount")
    total_tier = (f_conf.get("total_amount") or {}).get("tier")
    if total is None:
        total_txt = "I could not find the total amount."
    elif total_tier == "low":
        total_txt = f"The total amount appears to be {total} rupees, please check it on the bill."
    else:
        total_txt = f"The total amount is {total} rupees."
    out.append({"field": "total_amount", "text": total_txt})

    due = bill.get("due_date")
    due_tier = (f_conf.get("due_date") or {}).get("tier")
    if not due:
        due_txt = "I could not find the due date."
    elif due_tier == "low":
        due_txt = f"The due date looks like {due}, please confirm it on the bill."
    else:
        due_txt = f"Pay it by {due}."
    out.append({"field": "due_date", "text": due_txt})

    if bill.get("late_fee") is not None:
        out.append(
            {
                "field": "late_fee",
                "text": f"If you pay late, the extra fee is {bill['late_fee']} rupees.",
            }
        )

    period = bill.get("billing_period")
    if not period and bill.get("billing_period_start") and bill.get("billing_period_end"):
        period = f"{bill['billing_period_start']} to {bill['billing_period_end']}"
    if period:
        out.append({"field": "billing_period", "text": f"The billing period is {period}."})

    units = bill.get("units_kwh")
    prev_r, curr_r = bill.get("previous_reading"), bill.get("current_reading")
    prev_u = bill.get("previous_units_kwh")
    if units is not None:
        u_txt = f"You used {units} units"
        if prev_r is not None and curr_r is not None:
            u_txt += f" (meter reading {prev_r} to {curr_r})"
        if prev_u is not None:
            u_txt += f", compared to {prev_u} units last period"
        out.append({"field": "units_kwh", "text": u_txt + "."})

    # Major charge components (energy, fixed, taxes)
    major_parts = []
    if bill.get("energy_charges") is not None:
        major_parts.append(f"energy charges of {bill['energy_charges']} rupees")
    if bill.get("fixed_charges") is not None:
        major_parts.append(f"fixed charges of {bill['fixed_charges']} rupees")
    if bill.get("taxes") is not None:
        major_parts.append(f"taxes of {bill['taxes']} rupees")

    charges = bill.get("charges") or []
    if not major_parts and charges:
        for ch in charges:
            k = (ch.get("kind") or "").lower()
            if k in ("usage", "basic", "tax") and ch.get("description") and ch.get("amount") is not None:
                major_parts.append(f"{ch['description']} of {ch['amount']} rupees")
            if len(major_parts) >= 3:
                break
    if major_parts:
        out.append(
            {
                "field": "major_charges",
                "text": "Main charges include " + ", ".join(major_parts) + ".",
            }
        )

    # Outstanding previous balance (if printed at top level and not already an extra line)
    has_balance_line = any(
        classify_charge(c.get("description"), c.get("kind")) == "previous_balance"
        for c in charges
    )
    if bill.get("previous_balance") not in (None, 0) and not has_balance_line:
        out.append(
            {
                "field": "previous_balance",
                "text": f"An outstanding previous balance of {bill['previous_balance']} rupees is included.",
            }
        )

    # Additional charges worth checking
    shown = 0
    for i, c in enumerate(charges):
        cat = classify_charge(c.get("description"), c.get("kind"))
        if (c.get("kind") or "").lower() == "extra" or cat == "previous_balance":
            if c.get("description") and c.get("amount") is not None:
                out.append(
                    {
                        "field": f"charges.{i}",
                        "text": f"Look carefully at {c.get('description')}, {c.get('amount')} rupees.",
                    }
                )
                shown += 1
                if shown >= 4:
                    break

    # Discounts and payments received
    credit_parts = []
    if bill.get("payments_received") not in (None, 0):
        credit_parts.append(f"payments received of {abs(bill['payments_received'])} rupees")
    if bill.get("discounts") not in (None, 0):
        credit_parts.append(f"discounts of {abs(bill['discounts'])} rupees")
    if not credit_parts:
        for c in charges:
            cat = classify_charge(c.get("description"), c.get("kind"))
            if cat in ("discount", "payment") and c.get("description") and c.get("amount") is not None:
                credit_parts.append(f"{c['description']} of {abs(c['amount'])} rupees")
            if len(credit_parts) >= 2:
                break
    if credit_parts:
        out.append(
            {
                "field": "credits",
                "text": "Credits applied: " + " and ".join(credit_parts) + ".",
            }
        )

    # Calculation verification (distinguish arithmetic reconciliation from source-value confidence)
    if isinstance(math, dict):
        ver = math.get("verification")
        disp = math.get("display_status")
        if ver == "MATCH":
            if disp == "REVIEW_REQUIRED":
                out.append(
                    {
                        "field": "math",
                        "text": "The extracted charges add up to the total, but some numbers need review on the original bill.",
                    }
                )
            else:
                out.append(
                    {
                        "field": "math",
                        "text": "The extracted charges reconcile with the printed total.",
                    }
                )
        elif ver == "MISMATCH":
            diff = abs(math.get("difference") or 0)
            out.append(
                {
                    "field": "math",
                    "text": f"Arithmetic check found a difference of {diff} rupees between the lines and the printed total.",
                }
            )

    return out
