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
