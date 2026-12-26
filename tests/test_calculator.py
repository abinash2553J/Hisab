from decimal import Decimal

from services.bill_calculator import classify_charge, to_decimal, verify_bill


def test_standard_bill_matches():
    charges = [
        {"description": "Fixed charge", "amount": 120, "kind": "basic"},
        {"description": "Energy charge", "amount": 2160, "kind": "usage"},
        {"description": "Electricity duty", "amount": 200, "kind": "tax"},
    ]
    res = verify_bill(charges, 2480)
    assert res["verification"] == "MATCH"
    assert res["status"] == "match"
    assert res["printed_total"] == 2480
    assert res["calculated_total"] == 2480
    assert res["difference"] == 0


def test_subtotal_and_grand_total_rows_are_not_double_counted():
    charges = [
        {"description": "Fixed charge", "amount": 100, "kind": "basic"},
        {"description": "Energy charge", "amount": 900, "kind": "usage"},
        {"description": "Electricity duty", "amount": 50, "kind": "tax"},
        {"description": "Sub Total (Current Month)", "amount": 1050, "kind": "subtotal"},
        {"description": "Previous Balance B/F", "amount": 200, "kind": "balance"},
        {"description": "Net Amount Payable", "amount": 1250},
    ]
    res = verify_bill(charges, 1250)
    assert res["verification"] == "MATCH"
    assert res["calculated_total"] == 1250
    assert res["difference"] == 0
    reasons = {row["reason"] for row in res["excluded_lines"]}
    assert reasons == {"subtotal_covered_by_lines", "grand_total"}


def test_subtotal_used_when_no_component_lines_exist():
    charges = [
        {"description": "Total Current Charges", "amount": 1500},
        {"description": "Previous Arrears", "amount": 300},
        {"description": "Payment Received", "amount": 200},
    ]
    res = verify_bill(charges, 1600)
    assert res["verification"] == "MATCH"
    assert res["calculated_total"] == 1600


def test_discounts_rebates_payments_and_negative_adjustments():
    charges = [
        {"description": "Energy charge", "amount": 1000, "kind": "usage"},
        {"description": "Fixed charge", "amount": 150, "kind": "basic"},
        {"description": "GST", "amount": 90, "kind": "tax"},
        {"description": "Previous balance", "amount": 400, "kind": "balance"},
        {"description": "Payment received", "amount": 400, "kind": "payment"},
        {"description": "Prompt payment rebate", "amount": 40, "kind": "discount"},
        {"description": "Solar export credit", "amount": -60, "kind": "credit"},
        {"description": "Round off adjustment", "amount": "-0.35", "kind": "adjustment"},
    ]
    # 1000 + 150 + 90 + 400 - 400 - 40 - 60 - 0.35 = 1139.65 -> printed 1140 (within ₹1 rounding)
    res = verify_bill(charges, 1140)
    assert res["verification"] == "MATCH"
    assert res["calculated_total"] == 1139.65
    assert abs(Decimal(str(res["difference"]))) == Decimal("0.35")


def test_credit_worded_positive_adjustment_subtracts():
    charges = [
        {"description": "Energy charge", "amount": 500, "kind": "usage"},
        {"description": "Credit adjustment", "amount": 50, "kind": "adjustment"},
    ]
    res = verify_bill(charges, 450)
    assert res["verification"] == "MATCH"
    assert res["calculated_total"] == 450


def test_mismatch_detected_and_explained():
    charges = [
        {"description": "Fixed charge", "amount": 100, "kind": "basic"},
        {"description": "Energy charge", "amount": 800, "kind": "usage"},
    ]
    res = verify_bill(charges, 1050)
    assert res["verification"] == "MISMATCH"
    assert res["status"] == "mismatch"
    assert res["printed_total"] == 1050
    assert res["calculated_total"] == 900
    assert res["difference"] == -150
    assert "150" in res["explanation"]


def test_insufficient_data_cases():
    assert verify_bill([], 1000)["verification"] == "INSUFFICIENT_DATA"
    assert verify_bill(None, 1000)["verification"] == "INSUFFICIENT_DATA"
    assert verify_bill([{"description": "Usage", "amount": 500}], None)["verification"] == "INSUFFICIENT_DATA"
    assert verify_bill([{"description": "Usage", "amount": None}], 500)["verification"] == "INSUFFICIENT_DATA"
    assert verify_bill([{"description": "Total Payable", "amount": 500}], 500)["verification"] == "INSUFFICIENT_DATA"


def test_top_level_bill_fallback_reconciliation():
    bill = {
        "energy_charges": 1200,
        "fixed_charges": 150,
        "taxes": 75,
        "previous_balance": 200,
        "payments_received": 200,
        "discounts": 25,
        "total_amount": 1400,
        "charges": [],
    }
    res = verify_bill(bill)
    assert res["verification"] == "MATCH"
    assert res["calculated_total"] == 1400


def test_to_decimal_and_classify_helpers():
    assert to_decimal("₹1,234.50") == Decimal("1234.50")
    assert to_decimal(True) is None
    assert to_decimal("") is None
    assert classify_charge("Prompt Payment Rebate", "extra") == "discount"
    assert classify_charge("Electricity Duty @ 4%", None) == "tax"
    assert classify_charge("Subtotal (excl. tax)", None) == "subtotal_pre_tax"
    assert classify_charge("Subtotal (incl. GST)", None) == "subtotal_tax_inclusive"


def test_pre_tax_subtotal_plus_separate_tax_line_matches():
    charges = [
        {"description": "Subtotal (excl. tax)", "amount": 1000},
        {"description": "Electricity Duty", "amount": 180, "kind": "tax"},
    ]
    res = verify_bill(charges, 1180)
    assert res["verification"] == "MATCH"
    assert res["calculated_total"] == 1180
    assert res["difference"] == 0
    assert res["excluded_lines"] == []


def test_tax_inclusive_subtotal_plus_separate_tax_line_does_not_double_count():
    charges = [
        {"description": "Subtotal (incl. tax)", "amount": 1180},
        {"description": "Electricity Duty", "amount": 180, "kind": "tax"},
    ]
    res = verify_bill(charges, 1180)
    assert res["verification"] == "MATCH"
    assert res["calculated_total"] == 1180
    assert res["difference"] == 0
    assert res["excluded_lines"] == [
        {"description": "Electricity Duty", "reason": "tax_included_in_subtotal"}
    ]


def test_ambiguous_generic_subtotal_plus_tax_returns_insufficient_data():
    charges = [
        {"description": "Total Current Charges", "amount": 1000},
        {"description": "Electricity Duty", "amount": 180, "kind": "tax"},
    ]
    res = verify_bill(charges, 1180)
    assert res["verification"] == "INSUFFICIENT_DATA"
    assert res["status"] == "unknown"
    assert res["calculated_total"] is None
    assert "ambiguous" in res["explanation"].lower()


def test_structured_fields_disambiguate_subtotal_plus_tax_when_provided():
    bill = {
        "energy_charges": 900,
        "fixed_charges": 100,
        "taxes": 180,
        "total_amount": 1180,
        "charges": [
            {"description": "Total Current Charges", "amount": 1000},
            {"description": "Electricity Duty", "amount": 180, "kind": "tax"},
        ],
    }
    res = verify_bill(bill)
    assert res["verification"] == "MATCH"
    assert res["calculated_total"] == 1180


def test_multiple_unclassified_subtotals_return_insufficient_data():
    charges = [
        {"description": "Sub Total A", "amount": 1000},
        {"description": "Current Month Total", "amount": 1180},
    ]
    res = verify_bill(charges, 1180)
    assert res["verification"] == "INSUFFICIENT_DATA"
    assert res["calculated_total"] is None


def test_paired_pre_tax_and_tax_inclusive_subtotals_reconcile_cleanly():
    charges = [
        {"description": "Pre-tax subtotal", "amount": 1000},
        {"description": "Electricity Duty", "amount": 180, "kind": "tax"},
        {"description": "Tax-inclusive subtotal", "amount": 1180},
    ]
    res = verify_bill(charges, 1180)
    assert res["verification"] == "MATCH"
    assert res["calculated_total"] == 1180
    assert res["excluded_lines"] == [
        {
            "description": "Tax-inclusive subtotal",
            "reason": "tax_inclusive_subtotal_covered_by_pre_tax_and_tax",
        }
    ]


def test_unlabelled_or_unsupported_kind_charges_never_default_to_additive():
    # 1. Amount present, description absent, kind absent -> INSUFFICIENT_DATA
    res_no_desc = verify_bill([{"amount": 1000}], 1000)
    assert res_no_desc["verification"] == "INSUFFICIENT_DATA"
    assert res_no_desc["excluded_lines"] == [
        {"description": "row #1", "reason": "missing_or_ambiguous_classification"}
    ]

    # 2. Blank whitespace description + unknown kind -> INSUFFICIENT_DATA
    assert classify_charge("   ", "mystery_kind") == "unclassified"
    res_bad_kind = verify_bill(
        [{"description": "   ", "amount": 1000, "kind": "mystery_kind"}], 1000
    )
    assert res_bad_kind["verification"] == "INSUFFICIENT_DATA"
    assert res_bad_kind["excluded_lines"][0]["reason"] == "unsupported_kind:mystery_kind"

    # 3. Description present, but unsupported kind -> INSUFFICIENT_DATA
    res_desc_bad_kind = verify_bill(
        [{"description": "Fixed charge", "amount": 1000, "kind": "not_in_allowlist"}],
        1000,
    )
    assert res_desc_bad_kind["verification"] == "INSUFFICIENT_DATA"
    assert res_desc_bad_kind["excluded_lines"] == [
        {"description": "Fixed charge", "reason": "unsupported_kind:not_in_allowlist"}
    ]

    # 4. Contradictory/ambiguous description -> INSUFFICIENT_DATA
    res_contradictory = verify_bill(
        [{"description": "Sub Total / Prompt Payment Rebate", "amount": 1000}],
        1000,
    )
    assert res_contradictory["verification"] == "INSUFFICIENT_DATA"

    # 5. Placeholder description without explicit supported kind -> INSUFFICIENT_DATA
    assert verify_bill([{"description": "N/A", "amount": 1000}], 1000)["verification"] == "INSUFFICIENT_DATA"

    # 6. Explicit supported kind without description is allowed by arithmetic layer
    res_explicit_kind = verify_bill([{"amount": 1000, "kind": "usage"}], 1000)
    assert res_explicit_kind["verification"] == "MATCH"
    assert res_explicit_kind["used_charge_indices"] == [0]


