import json
import os
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("SARVAM_API_KEY", "test-key")

import main
from billing import days_left

SAMPLE_BILL = {
    "provider": "TPCODL",
    "due_date": "10 January 2027",
    "total_amount": 1234,
    "late_fee": 50,
    "charges": [
        {"description": "Energy charge", "amount": 1100, "kind": "usage"},
        {"description": "Meter rent", "amount": 134, "kind": "extra"},
    ],
}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "LOG", tmp_path / "results.jsonl")
    monkeypatch.setattr(main, "TTS_MODELS", ["bulbul:v4-flash", "bulbul:v4-pro"])
    main.used.clear()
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
        files={"file": ("bill.jpg", b"fake-image", "image/jpeg")},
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

    main.DAILY_LIMIT = 100
    try:
        for _ in range(50):
            client.post(
                "/api/scan",
                files={"file": ("bill.jpg", b"fake-image", "image/jpeg")},
                data={"lang": "en-IN"},
            )
        assert len(main.scans) == 50
        assert body["scan_id"] not in main.scans
    finally:
        main.DAILY_LIMIT = 15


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
        files={"file": ("bill.jpg", b"fake-image", "image/jpeg")},
        data={"lang": "en-IN"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["voice_lab"] is False

    ok = client.post("/api/speak", json={"scan_id": body["scan_id"], "label": "A"})
    assert ok.status_code == 200

    missing = client.post("/api/speak", json={"scan_id": body["scan_id"], "label": "B"})
    assert missing.status_code == 404


def test_script_saved_only_with_consent(client):
    s1 = client.post(
        "/api/scan",
        files={"file": ("bill.jpg", b"fake-image", "image/jpeg")},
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
        files={"file": ("bill.jpg", b"fake-image", "image/jpeg")},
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

    res = client.get("/api/results")
    assert res.status_code == 200
    assert s2["summary"] not in res.text
    totals = res.json()
    winner_key = f"{models1['A']} hi-IN"
    other_key = f"{models1['B']} hi-IN"
    assert totals[winner_key]["votes"] == 2
    assert totals[winner_key]["preferred"] == 1
    assert totals[other_key]["votes"] == 2
    assert totals[other_key]["preferred"] == 0
    assert set(totals[winner_key]) == {"votes", "preferred", "amount", "date", "names"}


def test_duplicate_vote_is_409(client):
    scan = client.post(
        "/api/scan",
        files={"file": ("bill.jpg", b"fake-image", "image/jpeg")},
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
