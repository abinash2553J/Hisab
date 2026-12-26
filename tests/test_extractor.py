import os
from types import SimpleNamespace

from fastapi.testclient import TestClient

os.environ.setdefault("SARVAM_API_KEY", "test-key")
import main
from services.bill_calculator import verify_bill
from tests.helpers import VALID_PNG
from services.bill_extractor import (
    ALL_SCALAR_FIELDS,
    assess_confidence,
    build_summary_segments,
    confidence_tier,
    evaluate_reconciliation,
    interpret_usage,
    normalize_bill,
)


def test_expanded_schema_contains_all_required_fields():
    props = set(main.SCHEMA["properties"].keys())
    expected = set(ALL_SCALAR_FIELDS) | {"charges"}
    assert expected <= props


def test_normalize_bill_keeps_missing_values_null_never_zero():
    norm = normalize_bill(
        {
            "provider": "  BESCOM  ",
            "bill_number": "",
            "due_date": "   ",
            "total_amount": "₹1,450.50",
            "units_kwh": "",
            "previous_reading": None,
            "discounts": None,
            "charges": [
                {"description": "Energy charge", "amount": "1,450.50", "kind": "USAGE"},
                {"description": "", "amount": ""},
            ],
        }
    )
    assert norm["provider"] == "BESCOM"
    assert norm["bill_number"] is None
    assert norm["due_date"] is None
    assert norm["total_amount"] == 1450.5
    assert norm["units_kwh"] is None
    assert norm["previous_reading"] is None
    assert norm["discounts"] is None
    assert len(norm["charges"]) == 1
    assert norm["charges"][0] == {
        "description": "Energy charge",
        "amount": 1450.5,
        "kind": "usage",
    }


def test_four_tier_confidence_classification_and_critical_attention():
    assert confidence_tier(1000, 0.92) == "high"
    assert confidence_tier(1000, 0.85) == "high"
    assert confidence_tier(1000, 0.84) == "review"
    assert confidence_tier(1000, 0.60) == "review"
    assert confidence_tier(1000, 0.59) == "low"
    assert confidence_tier(None, 0.99) == "unknown"
    assert confidence_tier(1000, None) == "unknown"

    bill = normalize_bill(
        {
            "provider": "TPCODL",
            "total_amount": 2480,
            "due_date": "18 January 2027",
            "bill_date": "01 January 2027",
            "units_kwh": None,
            "charges": [{"description": "Energy charge", "amount": 2480, "kind": "usage"}],
        }
    )
    annotations = {
        "provider": {"confidence": 0.95, "sources": [{"bbox_norm": [0.1, 0.1, 0.4, 0.2]}]},
        "total_amount": {"confidence": 0.52, "sources": [{"bbox_norm": [0.5, 0.7, 0.8, 0.8]}]},
        "due_date": {"confidence": 0.72},
        "bill_date": {"confidence": 0.90},
        "charges": [
            {
                "description": {"confidence": 0.91},
                "amount": {"confidence": 0.68, "sources": [{"bbox_norm": [0.5, 0.4, 0.8, 0.5]}]},
            }
        ],
    }
    conf = assess_confidence(bill, annotations)
    assert conf["fields"]["provider"] == {"tier": "high", "score": 0.95, "has_source": True}
    assert conf["fields"]["total_amount"] == {"tier": "low", "score": 0.52, "has_source": True}
    assert conf["fields"]["due_date"] == {"tier": "review", "score": 0.72, "has_source": False}
    assert conf["fields"]["units_kwh"]["tier"] == "unknown"
    assert conf["charges"][0]["tier"] == "review"
    assert conf["charges"][0]["score"] == 0.68
    assert conf["charges"][0]["has_source"] is True

    attn_by_field = {a["field"]: a["tier"] for a in conf["attention"]}
    assert attn_by_field == {"total_amount": "low", "due_date": "review"}


def test_usage_and_billing_period_interpretation():
    bill = normalize_bill(
        {
            "bill_date": "22 December 2026",
            "billing_period_start": "20 Nov 2026",
            "billing_period_end": "20 Dec 2026",
            "units_kwh": 220,
            "previous_reading": 1400,
            "current_reading": 1620,
            "previous_units_kwh": 200,
        }
    )
    usage = interpret_usage(bill)
    assert usage["billing_period"] == "20 Nov 2026 to 20 Dec 2026"
    assert usage["reading_delta"] == 220
    assert usage["usage_change_kwh"] == 20
    assert usage["usage_change_percent"] == 10.0


def test_summary_engine_covers_components_uncertainty_and_verification():
    bill = normalize_bill(
        {
            "provider": "TPWODL",
            "total_amount": 1850,
            "due_date": "25 January 2027",
            "billing_period_start": "01 Dec 2026",
            "billing_period_end": "31 Dec 2026",
            "units_kwh": 210,
            "previous_reading": 500,
            "current_reading": 710,
            "previous_units_kwh": 190,
            "energy_charges": 1300,
            "fixed_charges": 120,
            "taxes": 80,
            "previous_balance": 500,
            "payments_received": 100,
            "discounts": 50,
            "late_fee": 40,
            "charges": [],
        }
    )
    math = verify_bill(bill)
    conf = assess_confidence(
        bill,
        {"total_amount": {"confidence": 0.48}, "due_date": {"confidence": 0.91}},
    )
    segs = build_summary_segments(bill, math=math, confidence=conf)
    joined = " ".join(s["text"] for s in segs)

    assert "appears to be 1850 rupees, please check it on the bill" in joined
    assert "Pay it by 25 January 2027." in joined
    assert "01 Dec 2026 to 31 Dec 2026" in joined
    assert "210 units (meter reading 500 to 710), compared to 190 units last period" in joined
    assert "energy charges of 1300 rupees" in joined
    assert "outstanding previous balance of 500 rupees" in joined
    assert "payments received of 100 rupees and discounts of 50 rupees" in joined
    assert "extracted charges reconcile with the printed total" in joined


def test_confidence_aware_reconciliation_matrix():
    bill = normalize_bill(
        {
            "provider": "TPCODL",
            "total_amount": 1000,
            "charges": [
                {"description": "Fixed charge", "amount": 200, "kind": "basic"},
                {"description": "Energy charge", "amount": 800, "kind": "usage"},
            ],
        }
    )
    raw_math = verify_bill(bill)
    assert raw_math["verification"] == "MATCH"

    # 1. All participating inputs have high confidence -> ARITHMETIC_MATCH
    high_notes = {
        "total_amount": {"confidence": 0.95},
        "charges": [
            {"description": {"confidence": 0.92}, "amount": {"confidence": 0.96}},
            {"description": {"confidence": 0.90}, "amount": {"confidence": 0.94}},
        ],
    }
    rec_high = evaluate_reconciliation(bill, raw_math, assess_confidence(bill, high_notes))
    assert rec_high["display_status"] == "ARITHMETIC_MATCH"
    assert rec_high["confidence_review"]["status"] == "HIGH_CONFIDENCE"
    assert rec_high["confidence_review"]["fields"] == []

    # 2. Arithmetic matches, but total_amount confidence is low -> REVIEW_REQUIRED
    low_total_notes = {**high_notes, "total_amount": {"confidence": 0.51}}
    rec_low_total = evaluate_reconciliation(bill, raw_math, assess_confidence(bill, low_total_notes))
    assert rec_low_total["display_status"] == "REVIEW_REQUIRED"
    assert "total_amount" in rec_low_total["confidence_review"]["fields"]

    # 3. Arithmetic matches, but one charge amount confidence is low -> REVIEW_REQUIRED
    low_charge_notes = {
        "total_amount": {"confidence": 0.95},
        "charges": [
            {"description": {"confidence": 0.92}, "amount": {"confidence": 0.96}},
            {"description": {"confidence": 0.90}, "amount": {"confidence": 0.55}},
        ],
    }
    rec_low_charge = evaluate_reconciliation(bill, raw_math, assess_confidence(bill, low_charge_notes))
    assert rec_low_charge["display_status"] == "REVIEW_REQUIRED"
    assert "charges.1.amount" in rec_low_charge["confidence_review"]["fields"]

    # 4. Confidence missing for a participating charge -> unknown -> REVIEW_REQUIRED (never treated as high)
    missing_conf_notes = {
        "total_amount": {"confidence": 0.95},
        "charges": [
            {"description": {"confidence": 0.92}, "amount": {"confidence": 0.96}},
            {"description": {"confidence": 0.90}, "amount": {}},
        ],
    }
    rec_unknown = evaluate_reconciliation(bill, raw_math, assess_confidence(bill, missing_conf_notes))
    assert rec_unknown["display_status"] == "REVIEW_REQUIRED"
    assert "charges.1.amount" in rec_unknown["confidence_review"]["fields"]

    # 5. Arithmetic mismatch with high confidence -> MISMATCH
    mismatch_bill = {**bill, "total_amount": 1200}
    rec_mismatch = evaluate_reconciliation(
        mismatch_bill, verify_bill(mismatch_bill), assess_confidence(mismatch_bill, high_notes)
    )
    assert rec_mismatch["display_status"] == "MISMATCH"
    assert rec_mismatch["confidence_review"]["status"] == "HIGH_CONFIDENCE"

    # 6. Insufficient arithmetic data -> INSUFFICIENT_DATA regardless of confidence
    incomplete_bill = normalize_bill({"provider": "TPCODL", "total_amount": 1000, "charges": []})
    rec_insuff = evaluate_reconciliation(
        incomplete_bill,
        verify_bill(incomplete_bill),
        assess_confidence(incomplete_bill, {"total_amount": {"confidence": 0.99}}),
    )
    assert rec_insuff["display_status"] == "INSUFFICIENT_DATA"


def test_frontend_never_renders_green_match_for_review_required_and_avoids_verified_overclaim():
    from pathlib import Path

    root = Path(__file__).parent.parent
    app_js = (root / "static" / "app.js").read_text(encoding="utf-8")
    index_html = (root / "static" / "index.html").read_text(encoding="utf-8")
    assert 'displayStatus === "ARITHMETIC_MATCH"' in app_js
    assert 'displayStatus === "REVIEW_REQUIRED"' in app_js
    assert 'mathCard.classList.add("is-review")' in app_js
    assert "Bill is verified" not in app_js and "Bill is verified" not in index_html


def test_classification_and_description_confidence_required_for_green_match():
    # 1. Missing description confidence on a described row prevents green match even if amount is high
    bill_desc = normalize_bill(
        {
            "total_amount": 1000,
            "charges": [{"description": "Energy charge", "amount": 1000, "kind": "usage"}],
        }
    )
    math_desc = verify_bill(bill_desc)
    notes_missing_desc_conf = {
        "total_amount": {"confidence": 0.96},
        "charges": [{"amount": {"confidence": 0.97}}],  # no description confidence
    }
    rec_missing_desc = evaluate_reconciliation(
        bill_desc, math_desc, assess_confidence(bill_desc, notes_missing_desc_conf)
    )
    assert rec_missing_desc["display_status"] == "REVIEW_REQUIRED"
    assert "charges.0.description" in rec_missing_desc["confidence_review"]["fields"]

    # 2. Explicit supported kind without description: accepted ONLY when kind/row classification confidence is high
    bill_kind_only = normalize_bill(
        {
            "total_amount": 1000,
            "charges": [{"description": None, "amount": 1000, "kind": "usage"}],
        }
    )
    math_kind = verify_bill(bill_kind_only)
    assert math_kind["verification"] == "MATCH"

    # Missing kind confidence -> REVIEW_REQUIRED
    rec_no_kind_conf = evaluate_reconciliation(
        bill_kind_only,
        math_kind,
        assess_confidence(
            bill_kind_only,
            {"total_amount": {"confidence": 0.95}, "charges": [{"amount": {"confidence": 0.98}}]},
        ),
    )
    assert rec_no_kind_conf["display_status"] == "REVIEW_REQUIRED"
    assert "charges.0.kind" in rec_no_kind_conf["confidence_review"]["fields"]

    # High amount + high kind confidence -> ARITHMETIC_MATCH
    rec_with_kind_conf = evaluate_reconciliation(
        bill_kind_only,
        math_kind,
        assess_confidence(
            bill_kind_only,
            {
                "total_amount": {"confidence": 0.95},
                "charges": [{"amount": {"confidence": 0.98}, "kind": {"confidence": 0.93}}],
            },
        ),
    )
    assert rec_with_kind_conf["display_status"] == "ARITHMETIC_MATCH"

    # 3. Excluded grand-total/subtotal row with low/missing confidence does not penalize active high-confidence lines
    bill_with_excluded = normalize_bill(
        {
            "total_amount": 1000,
            "charges": [
                {"description": "Energy charge", "amount": 1000, "kind": "usage"},
                {"description": "Net Amount Payable", "amount": 1000},
            ],
        }
    )
    math_excl = verify_bill(bill_with_excluded)
    assert math_excl["used_charge_indices"] == [0]
    assert math_excl["excluded_lines"] == [
        {"description": "Net Amount Payable", "reason": "grand_total"}
    ]
    rec_excl = evaluate_reconciliation(
        bill_with_excluded,
        math_excl,
        assess_confidence(
            bill_with_excluded,
            {
                "total_amount": {"confidence": 0.96},
                "charges": [
                    {"description": {"confidence": 0.94}, "amount": {"confidence": 0.97}},
                    {"description": {"confidence": 0.30}, "amount": {}},  # excluded row
                ],
            },
        ),
    )
    assert rec_excl["display_status"] == "ARITHMETIC_MATCH"



def test_scan_endpoint_returns_confidence_and_usage(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "hisab.db")
    main.scans.clear()
    monkeypatch.setattr(
        main,
        "extract",
        lambda name, data, mime, doc_lang="en-IN": SimpleNamespace(
            result={
                "bill_number": "INV-9001",
                "provider": "CESU",
                "total_amount": 640,
                "due_date": None,
                "units_kwh": 110,
                "previous_reading": 300,
                "current_reading": 410,
            },
            annotations={"total_amount": {"confidence": 0.55}},
        ),
    )
    client = TestClient(main.app)
    res = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"output_language": "en-IN"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["bill"]["bill_number"] == "INV-9001"
    assert body["bill"]["due_date"] is None
    assert body["confidence"]["fields"]["total_amount"]["tier"] == "low"
    assert body["confidence"]["fields"]["due_date"]["tier"] == "unknown"
    assert body["usage"]["reading_delta"] == 110
