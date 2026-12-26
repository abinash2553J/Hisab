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
    assert conf["charges"][0] == {"tier": "review", "score": 0.68, "has_source": True}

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
    assert "printed charges add up to the total payable" in joined


def test_scan_endpoint_returns_confidence_and_usage(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "hisab.db")
    main.used.clear()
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
