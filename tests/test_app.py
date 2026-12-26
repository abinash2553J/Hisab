import csv
import io
import json
import os
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

os.environ.setdefault("SARVAM_API_KEY", "test-key")

import main
from billing import check_total, days_left
from tests.helpers import VALID_PNG

SAMPLE_BILL = {
    "provider": "Sunbeam Power Company",
    "bill_date": "20 December 2026",
    "billing_period": "November 2026",
    "due_date": "10 January 2027",
    "units_kwh": 186,
    "total_amount": 1234,
    "late_fee": 50,
    "charges": [
        {"description": "Fixed charge", "amount": 80, "kind": "basic"},
        {"description": "Energy charge (186 units)", "amount": 837, "kind": "usage"},
        {"description": "Electricity duty", "amount": 37, "kind": "tax"},
        {"description": "Meter rent", "amount": 40, "kind": "extra"},
        {"description": "Previous arrears", "amount": 215, "kind": "extra"},
        {"description": "Late payment surcharge (last bill)", "amount": 25, "kind": "extra"},
    ],
}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "hisab.db")
    monkeypatch.setattr(main, "LOG", tmp_path / "results.jsonl")
    monkeypatch.setattr(main, "TTS_MODELS", ["bulbul:v4-flash", "bulbul:v4-pro"])
    if hasattr(main, "scans"):
        main.scans.clear()
    monkeypatch.setattr(
        main,
        "extract",
        lambda name, data, mime: SimpleNamespace(result=SAMPLE_BILL, annotations={}),
    )
    monkeypatch.setattr(
        main,
        "post",
        lambda path, body: {"translated_text": "TPCODL bill total 1234 rupees."},
    )
    calls = []

    def fake_speak(text, lang, model):
        calls.append((text, lang, model))
        return "UklGRg=="

    monkeypatch.setattr(main, "speak", fake_speak)
    c = TestClient(main.app)
    c.speak_calls = calls
    return c


def test_days_left():
    today = date(2026, 12, 25)
    assert days_left("10 January 2027", today) == 16
    assert days_left("10th January 2027", today) == 16
    assert days_left("20 Dec 2026", today) == -5
    assert days_left("03/04/2027", today) is None
    assert days_left(None, today) is None


def test_scan_hides_models(client):
    r = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"lang": "od-IN"},
    )
    assert r.status_code == 200
    assert "bulbul" not in r.text.lower()
    assert client.speak_calls == []
    body = r.json()
    assert set(body) >= {"scan_id", "bill", "notes", "summary", "days_left", "voice_lab"}
    assert body["voice_lab"] is True
    assert isinstance(body["days_left"], int)

    s1 = client.post("/api/speak", json={"scan_id": body["scan_id"], "label": "A"})
    assert s1.status_code == 200
    assert "bulbul" not in s1.text.lower()
    assert s1.json() == {"audio": "UklGRg=="}
    assert len(client.speak_calls) == 1

    s2 = client.post("/api/speak", json={"scan_id": body["scan_id"], "label": "A"})
    assert s2.status_code == 200
    assert len(client.speak_calls) == 1
    assert client.get("/static/index.html").status_code == 200

    old_ip, old_glob = main.PER_IP_DAILY_LIMIT, main.GLOBAL_DAILY_LIMIT
    main.PER_IP_DAILY_LIMIT = 100
    main.GLOBAL_DAILY_LIMIT = 100
    try:
        for _ in range(50):
            client.post(
                "/api/scan",
                files={"file": ("bill.png", VALID_PNG, "image/png")},
                data={"lang": "en-IN"},
            )
        assert len(main.scans) == 50
        assert body["scan_id"] not in main.scans
    finally:
        main.PER_IP_DAILY_LIMIT, main.GLOBAL_DAILY_LIMIT = old_ip, old_glob


def test_unknown_scan_is_404(client):
    r1 = client.post("/api/speak", json={"scan_id": "missing", "label": "A"})
    assert r1.status_code == 404
    assert r1.json()["detail"] == "Scan the bill again."

    r2 = client.post(
        "/api/feedback",
        json={
            "scan_id": "missing",
            "winner": "A",
            "caught": {
                "A": {"amount": True, "date": True, "names": True},
                "B": {"amount": False, "date": False, "names": False},
            },
            "comment": "",
            "share_script": False,
        },
    )
    assert r2.status_code == 404
    assert r2.json()["detail"] == "Scan the bill again."


def test_single_model_disables_lab(client, monkeypatch):
    monkeypatch.setattr(main, "TTS_MODELS", ["bulbul:v4-flash"])
    r = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"lang": "en-IN"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["voice_lab"] is False

    ok = client.post("/api/speak", json={"scan_id": body["scan_id"], "label": "A"})
    assert ok.status_code == 200

    missing = client.post("/api/speak", json={"scan_id": body["scan_id"], "label": "B"})
    assert missing.status_code == 404


def test_script_saved_only_with_consent(client, monkeypatch):
    monkeypatch.setattr(main, "ADMIN_TOKEN", "s3cret")
    s1 = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"lang": "hi-IN"},
    ).json()

    f1 = client.post(
        "/api/feedback",
        json={
            "scan_id": s1["scan_id"],
            "winner": "A",
            "caught": {
                "A": {"amount": True, "date": True, "names": False},
                "B": {"amount": True, "date": False, "names": False},
            },
            "comment": "x" * 350,
            "share_script": False,
        },
    )
    assert f1.status_code == 200
    models1 = f1.json()["models"]
    assert set(models1.keys()) == {"A", "B"}
    assert set(models1.values()) == {"bulbul:v4-flash", "bulbul:v4-pro"}

    lines = main.LOG.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert s1["summary"] not in lines[0]
    assert len(json.loads(lines[0])["comment"]) == 300

    s2 = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"lang": "hi-IN"},
    ).json()
    f2 = client.post(
        "/api/feedback",
        json={
            "scan_id": s2["scan_id"],
            "winner": "same",
            "caught": {
                "A": {"amount": True, "date": True, "names": True},
                "B": {"amount": True, "date": True, "names": True},
            },
            "comment": "Both clear",
            "share_script": True,
        },
    )
    assert f2.status_code == 200
    lines = main.LOG.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert s2["summary"] in lines[1]

    res = client.get("/api/results", headers={"X-Admin-Token": "s3cret"})
    assert res.status_code == 200
    assert s2["summary"] not in res.text
    totals = res.json()
    winner_key = f"{models1['A']} hi-IN"
    other_key = f"{models1['B']} hi-IN"
    assert totals[winner_key]["votes"] == 2
    assert totals[winner_key]["preferred"] == 1
    assert totals[other_key]["votes"] == 2
    assert totals[other_key]["preferred"] == 0
    assert set(totals[winner_key]) >= {"votes", "preferred", "amount", "date", "names"}


def test_duplicate_vote_is_409(client):
    scan = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"lang": "od-IN"},
    ).json()
    payload = {
        "scan_id": scan["scan_id"],
        "winner": "A",
        "caught": {
            "A": {"amount": True, "date": True, "names": True},
            "B": {"amount": False, "date": True, "names": False},
        },
        "comment": "",
        "share_script": False,
    }

    first = client.post("/api/feedback", json=payload)
    assert first.status_code == 200

    second = client.post("/api/feedback", json=payload)
    assert second.status_code == 409
    assert second.json()["detail"] == "You've already voted on this bill."
    assert len(main.LOG.read_text(encoding="utf-8").splitlines()) == 1


def test_missing_units_stays_null(client, monkeypatch):
    props = main.SCHEMA["properties"]
    assert {"bill_date", "billing_period", "units_kwh"} <= set(props)
    charge_props = props["charges"]["items"]["properties"]
    assert "credit" in charge_props["kind"]["description"]
    assert "negative" in charge_props["amount"]["description"]

    sample_res = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"lang": "en-IN"},
    )
    assert sample_res.status_code == 200
    sample_bill = sample_res.json()["bill"]
    assert sample_bill["units_kwh"] == 186
    assert sample_bill["bill_date"] == "20 December 2026"
    assert sample_bill["billing_period"] == "November 2026"

    monkeypatch.setattr(
        main,
        "extract",
        lambda name, data, mime: SimpleNamespace(
            result={"provider": "Phone Co", "total_amount": 499, "due_date": "10 January 2027"},
            annotations={},
        ),
    )
    missing_res = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"lang": "en-IN"},
    )
    assert missing_res.status_code == 200
    missing_bill = missing_res.json()["bill"]
    assert missing_bill["units_kwh"] is None
    assert missing_bill["billing_period"] is None
    assert missing_bill["bill_date"] is None


def test_check_total(client):
    sample_charges = SAMPLE_BILL["charges"]
    assert check_total(sample_charges, 1234) == {"status": "match", "difference": 0}
    assert check_total(sample_charges, 1234.75)["status"] == "match"

    gap = check_total(sample_charges, 1284)
    assert gap["status"] == "mismatch"
    assert abs(gap["difference"]) == 50

    with_credit = [{"amount": 500, "kind": "usage"}, {"amount": -45, "kind": "credit"}]
    assert check_total(with_credit, 455) == {"status": "match", "difference": 0}

    assert check_total([{"amount": 500}, {"amount": None}], 500) == {
        "status": "unknown",
        "difference": None,
    }
    assert check_total(sample_charges, None) == {
        "status": "unknown",
        "difference": None,
    }
    assert check_total([], 1234) == {"status": "unknown", "difference": None}

    res = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"lang": "en-IN"},
    )
    assert res.status_code == 200
    math_body = res.json()["math"]
    assert math_body["status"] == "match"
    assert math_body["verification"] == "MATCH"
    assert math_body["difference"] == 0


def test_correction_clears_audio(client):
    scan = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"lang": "en-IN"},
    ).json()
    scan_id = scan["scan_id"]

    s1 = client.post("/api/speak", json={"scan_id": scan_id, "label": "A"})
    assert s1.status_code == 200
    assert len(client.speak_calls) == 1

    c1 = client.post(
        "/api/correct",
        json={"scan_id": scan_id, "field": "total_amount", "value": 1284},
    )
    assert c1.status_code == 200
    body1 = c1.json()
    assert body1["bill"]["total_amount"] == 1284
    assert body1["math"]["status"] == "mismatch"
    assert abs(body1["math"]["difference"]) == 50
    assert main.scans[scan_id]["audio"] == {}

    s2 = client.post("/api/speak", json={"scan_id": scan_id, "label": "A"})
    assert s2.status_code == 200
    assert len(client.speak_calls) == 2
    assert "1284 rupees" in client.speak_calls[-1][0]

    c2 = client.post(
        "/api/correct",
        json={"scan_id": scan_id, "field": "due_date", "value": "20 January 2027"},
    )
    assert c2.status_code == 200
    assert c2.json()["bill"]["due_date"] == "20 January 2027"
    assert main.scans[scan_id]["audio"] == {}


def test_no_correction_after_vote(client):
    scan = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"lang": "od-IN"},
    ).json()
    scan_id = scan["scan_id"]

    vote = client.post(
        "/api/feedback",
        json={
            "scan_id": scan_id,
            "winner": "A",
            "caught": {
                "A": {"amount": True, "date": True, "names": True},
                "B": {"amount": True, "date": False, "names": False},
            },
            "comment": "",
            "share_script": False,
        },
    )
    assert vote.status_code == 200

    blocked = client.post(
        "/api/correct",
        json={"scan_id": scan_id, "field": "total_amount", "value": 999},
    )
    assert blocked.status_code == 409
    assert main.scans[scan_id]["bill"]["total_amount"] == 1234


def test_correction_limit_and_unchanged_noop(client):
    scan = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"lang": "en-IN"},
    ).json()
    scan_id = scan["scan_id"]

    client.post("/api/speak", json={"scan_id": scan_id, "label": "A"})
    assert len(client.speak_calls) == 1

    # Unchanged values (including equivalent Decimal "1234.00") do not count or clear audio
    same_amt = client.post(
        "/api/correct",
        json={"scan_id": scan_id, "field": "total_amount", "value": "1234.00"},
    )
    assert same_amt.status_code == 200
    assert main.scans[scan_id].get("corrections", 0) == 0
    assert "A" in main.scans[scan_id]["audio"]

    same_due = client.post(
        "/api/correct",
        json={"scan_id": scan_id, "field": "due_date", "value": "  10 January 2027  "},
    )
    assert same_due.status_code == 200
    assert main.scans[scan_id].get("corrections", 0) == 0
    assert "A" in main.scans[scan_id]["audio"]

    # Three actual changes succeed; the fourth returns 429
    for amount in (1250, 1260, 1270):
        r = client.post(
            "/api/correct",
            json={"scan_id": scan_id, "field": "total_amount", "value": amount},
        )
        assert r.status_code == 200

    over = client.post(
        "/api/correct",
        json={"scan_id": scan_id, "field": "total_amount", "value": 1280},
    )
    assert over.status_code == 429
    assert main.scans[scan_id]["bill"]["total_amount"] == 1270


def test_segments_follow_bill_order(client):
    raw_math = main.verify_bill(SAMPLE_BILL)
    rec = main.evaluate_reconciliation(SAMPLE_BILL, raw_math, main.assess_confidence(SAMPLE_BILL, {}))
    math_res = {**raw_math, "display_status": rec["display_status"], "confidence_review": rec["confidence_review"]}
    segs = main.segments(SAMPLE_BILL, math=math_res)
    assert [s["field"] for s in segs] == [
        "provider",
        "total_amount",
        "due_date",
        "late_fee",
        "billing_period",
        "units_kwh",
        "major_charges",
        "charges.3",
        "charges.4",
        "charges.5",
        "math",
    ]

    r = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"lang": "en-IN"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["segments"] == segs
    assert body["summary"] == " ".join(s["text"] for s in segs)[:900]

    # Voice Lab full clip uses the exact same segments joined in order
    full = client.post("/api/speak", json={"scan_id": body["scan_id"], "label": "A"})
    assert full.status_code == 200
    assert client.speak_calls[-1][0] == " ".join(s["text"] for s in segs)[:900]


def test_segment_audio_is_cached(client):
    scan = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"lang": "en-IN"},
    ).json()
    scan_id = scan["scan_id"]

    r1 = client.post(
        "/api/speak",
        json={"scan_id": scan_id, "label": "A", "segment": 1},
    )
    assert r1.status_code == 200
    assert len(client.speak_calls) == 1
    assert client.speak_calls[0][0] == scan["segments"][1]["text"]

    r2 = client.post(
        "/api/speak",
        json={"scan_id": scan_id, "label": "A", "segment": 1},
    )
    assert r2.status_code == 200
    assert len(client.speak_calls) == 1

    out_of_range = client.post(
        "/api/speak",
        json={"scan_id": scan_id, "label": "A", "segment": 99},
    )
    assert out_of_range.status_code == 404


def test_deleted_scan_is_404(client):
    scan_id = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"lang": "en-IN"},
    ).json()["scan_id"]

    assert client.delete(f"/api/scan/{scan_id}").status_code == 200
    assert scan_id not in main.scans

    gone = client.post("/api/speak", json={"scan_id": scan_id, "label": "A"})
    assert gone.status_code == 404
    assert gone.json()["detail"] == "Scan the bill again."
    assert client.delete(f"/api/scan/{scan_id}").status_code == 404


def test_logs_skip_bill_text(monkeypatch, capsys):
    class FakeResponse:
        status_code = 500
        text = "Sunbeam Power 1234 rupees"
        headers = {"x-request-id": "req-123"}

        def json(self):
            return {"error": {"message": "Sunbeam Power 1234 rupees"}}

    monkeypatch.setattr(main.httpx, "post", lambda *a, **k: FakeResponse())
    with pytest.raises(HTTPException):
        main.post("translate", {"input": "Sunbeam Power 1234 rupees"})
    out = capsys.readouterr().out
    assert "500" in out and "req-123" in out
    assert "Sunbeam" not in out and "1234" not in out


def vote(client, comment="", ratings=None):
    scan_id = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"lang": "hi-IN"},
    ).json()["scan_id"]
    body = {
        "scan_id": scan_id,
        "winner": "A",
        "caught": {
            "A": {"amount": True, "date": True, "names": True},
            "B": {"amount": False, "date": True, "names": False},
        },
        "comment": comment,
        "share_script": False,
    }
    if ratings is not None:
        body["ratings"] = ratings
    return client.post("/api/feedback", json=body)


def test_report_needs_token(client, monkeypatch):
    monkeypatch.setattr(main, "ADMIN_TOKEN", "")
    assert client.get("/api/report.csv").status_code == 403
    assert client.get("/api/report.csv", headers={"X-Admin-Token": ""}).status_code == 403

    monkeypatch.setattr(main, "ADMIN_TOKEN", "s3cret")
    assert client.get("/api/report.csv").status_code == 403
    assert client.get("/api/report.csv", headers={"X-Admin-Token": "nope"}).status_code == 403
    ok = client.get("/api/report.csv", headers={"X-Admin-Token": "s3cret"})
    assert ok.status_code == 200
    assert ok.headers["content-type"].startswith("text/csv")


def test_csv_escapes_formulas(client, monkeypatch):
    monkeypatch.setattr(main, "ADMIN_TOKEN", "s3cret")
    bad = vote(client, ratings={"A": {"clarity": 6}})
    assert bad.status_code == 422

    ok = vote(
        client,
        comment='=HYPERLINK("http://x")',
        ratings={"A": {"clarity": 5, "pacing": 4, "issue": "numbers"}, "B": {"clarity": 2}},
    )
    assert ok.status_code == 200

    text = client.get("/api/report.csv", headers={"X-Admin-Token": "s3cret"}).text
    rows = list(csv.DictReader(io.StringIO(text)))
    assert len(rows) == 2
    by_label = {r["label"]: r for r in rows}
    assert by_label["A"]["comment"].startswith("'=")
    assert by_label["A"]["clarity"] == "5"
    assert by_label["A"]["issue"] == "numbers"
    assert by_label["A"]["voice"] == main.VOICES["hi-IN"]
    assert by_label["A"]["language"] == "hi-IN"
    assert by_label["B"]["clarity"] == "2"
    assert {r["model"] for r in rows} == {"bulbul:v4-flash", "bulbul:v4-pro"}
    assert main.safe_cell("+1") == "'+1" and main.safe_cell("-2") == "'-2"
    assert main.safe_cell("@x") == "'@x" and main.safe_cell("fine") == "fine"


def scan_bill(client, monkeypatch, bill):
    monkeypatch.setattr(
        main, "extract", lambda name, data, mime: SimpleNamespace(result=bill, annotations={})
    )
    r = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"lang": "en-IN"},
    )
    assert r.status_code == 200
    return r.json()["scan_id"]


def test_compare_new_charge(client, monkeypatch):
    prev_id = scan_bill(client, monkeypatch, SAMPLE_BILL)
    cur_bill = {
        **SAMPLE_BILL,
        "total_amount": 1284,
        "units_kwh": 200,
        "charges": [
            {"description": "  FIXED CHARGE ", "amount": 80, "kind": "basic"},
            {"description": "Energy charge (186 units)", "amount": 900, "kind": "usage"},
            {"description": "Green energy cess", "amount": 25, "kind": "extra"},
        ],
    }
    cur_id = scan_bill(client, monkeypatch, cur_bill)

    r = client.post("/api/compare", json={"previous_id": prev_id, "current_id": cur_id})
    assert r.status_code == 200
    body = r.json()
    assert body["provider_differs"] is False
    assert body["total"] == {"previous": 1234, "current": 1284, "change": 50, "percent": 4.1}
    assert body["units"]["change"] == 14
    by_status = {}
    for ch in body["charges"]:
        by_status.setdefault(ch["status"], []).append(ch["name"])
    assert by_status["same"] == ["FIXED CHARGE"]
    assert by_status["changed"] == ["Energy charge (186 units)"]
    assert by_status["new"] == ["Green energy cess"]
    assert set(by_status["gone"]) == {
        "Electricity duty", "Meter rent", "Previous arrears", "Late payment surcharge (last bill)"
    }

    other_id = scan_bill(client, monkeypatch, {**cur_bill, "provider": "Other Power Ltd"})
    r2 = client.post("/api/compare", json={"previous_id": prev_id, "current_id": other_id})
    assert r2.json()["provider_differs"] is True

    assert client.post("/api/compare", json={"previous_id": cur_id, "current_id": cur_id}).status_code == 400
    assert client.post("/api/compare", json={"previous_id": "gone", "current_id": cur_id}).status_code == 404


def test_compare_zero_baseline(client, monkeypatch):
    prev_id = scan_bill(
        client, monkeypatch,
        {"provider": "Sunbeam Power Company", "total_amount": 0, "units_kwh": None,
         "charges": [{"description": "Meter rent", "amount": 0, "kind": "extra"}]},
    )
    cur_id = scan_bill(
        client, monkeypatch,
        {"provider": "Sunbeam Power Company", "total_amount": 500, "units_kwh": 90,
         "charges": [{"description": "Meter rent", "amount": 40, "kind": "extra"}]},
    )
    body = client.post("/api/compare", json={"previous_id": prev_id, "current_id": cur_id}).json()
    assert body["total"]["change"] == 500 and body["total"]["percent"] is None
    assert body["units"] == {"previous": None, "current": 90, "change": None, "percent": None}
    assert body["charges"][0]["change"] == 40 and body["charges"][0]["percent"] is None


def test_landing_and_app_routes(client):
    home = client.get("/")
    assert home.status_code == 200
    assert "/app" in home.text
    assert "lang-tabs-overlay" in home.text

    scanner = client.get("/app")
    assert scanner.status_code == 200
    assert 'id="upload-btn"' in scanner.text

    for asset in ("/static/design-tokens.css", "/static/landing.css", "/static/landing.js"):
        assert client.get(asset).status_code == 200
