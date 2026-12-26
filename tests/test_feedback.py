import os
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("SARVAM_API_KEY", "test-key")
import main
from services.storage import get_evaluation
from tests.helpers import VALID_PNG


@pytest.fixture
def fb_client(monkeypatch, tmp_path):
    db_file = tmp_path / "hisab.db"
    monkeypatch.setattr(main, "DB_PATH", db_file)
    monkeypatch.setattr(main, "LOG", tmp_path / "results.jsonl")
    monkeypatch.setattr(main, "ADMIN_TOKEN", "admin-secret-token")
    monkeypatch.setattr(main, "TTS_MODELS", ["bulbul:v4-flash", "bulbul:v4-pro"])
    main.used.clear()
    main.scans.clear()
    monkeypatch.setattr(
        main,
        "extract",
        lambda name, data, mime, doc_lang="en-IN": SimpleNamespace(
            result={"provider": "TPCODL", "total_amount": 1100, "due_date": "12 January 2027"},
            annotations={},
        ),
    )
    monkeypatch.setattr(
        main,
        "post",
        lambda path, body: {"translated_text": "\n".join(body["input"].splitlines())},
    )
    return TestClient(main.app)


def _vote_payload(scan_id: str, winner: str = "A") -> dict:
    return {
        "scan_id": scan_id,
        "winner": winner,
        "caught": {
            "A": {"amount": True, "date": True, "names": True, "clarity": True},
            "B": {"amount": True, "date": False, "names": False, "clarity": False},
        },
        "comment": "Clear numbers",
        "share_script": False,
    }


def test_unauthorized_results_and_csv_access_rejected(fb_client, monkeypatch):
    assert fb_client.get("/api/results").status_code == 403
    assert fb_client.get("/api/results", headers={"X-Admin-Token": "wrong"}).status_code == 403
    assert fb_client.get("/api/report.csv").status_code == 403

    # Authorized via X-Admin-Token or Bearer token succeeds
    assert (
        fb_client.get("/api/results", headers={"X-Admin-Token": "admin-secret-token"}).status_code
        == 200
    )
    assert (
        fb_client.get(
            "/api/results", headers={"Authorization": "Bearer admin-secret-token"}
        ).status_code
        == 200
    )

    # When ADMIN_TOKEN is unset, even empty token is rejected
    monkeypatch.setattr(main, "ADMIN_TOKEN", "")
    assert fb_client.get("/api/results").status_code == 403


def test_persistent_vote_and_duplicate_prevention_across_server_restart(fb_client):
    scan = fb_client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"output_language": "od-IN"},
    ).json()
    scan_id = scan["scan_id"]

    # Simulate server restart wiping in-memory caches before voting
    main.scans.clear()
    main.used.clear()

    first_vote = fb_client.post("/api/feedback", json=_vote_payload(scan_id, "A"))
    assert first_vote.status_code == 200
    models = first_vote.json()["models"]
    assert set(models.values()) == {"bulbul:v4-flash", "bulbul:v4-pro"}

    # Simulate another restart and attempt duplicate vote
    main.scans.clear()
    dup_vote = fb_client.post("/api/feedback", json=_vote_payload(scan_id, "B"))
    assert dup_vote.status_code == 409

    res = fb_client.get(
        "/api/results", headers={"X-Admin-Token": "admin-secret-token"}
    ).json()
    winner_key = f"{models['A']} od-IN"
    assert res[winner_key]["votes"] == 1
    assert res[winner_key]["preferred"] == 1
    assert res[winner_key]["clarity"] == 1


def test_rate_limits_survive_restart_and_enforce_per_ip_and_global_budgets(
    fb_client, monkeypatch
):
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "1")
    monkeypatch.setattr(main, "PER_IP_DAILY_LIMIT", 2)
    monkeypatch.setattr(main, "GLOBAL_DAILY_LIMIT", 3)
    monkeypatch.setattr(main, "DAILY_LIMIT", 2)

    # IP 1 uses 2 scans
    for _ in range(2):
        r = fb_client.post(
            "/api/scan",
            files={"file": ("bill.png", VALID_PNG, "image/png")},
            data={"output_language": "en-IN"},
            headers={"X-Forwarded-For": "203.0.113.10"},
        )
        assert r.status_code == 200

    # Simulate server restart (in-memory `used` cleared, SQLite retains counts)
    main.used.clear()

    # IP 1's 3rd scan is blocked by per-IP limit
    blocked_ip1 = fb_client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"output_language": "en-IN"},
        headers={"X-Forwarded-For": "203.0.113.10"},
    )
    assert blocked_ip1.status_code == 429

    # IP 2 can still use the remaining 1 scan in global budget (total = 3)
    ok_ip2 = fb_client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"output_language": "en-IN"},
        headers={"X-Forwarded-For": "203.0.113.20"},
    )
    assert ok_ip2.status_code == 200

    # IP 3 is now blocked by global daily API budget
    blocked_global = fb_client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"output_language": "en-IN"},
        headers={"X-Forwarded-For": "203.0.113.30"},
    )
    assert blocked_global.status_code == 429


def test_feedback_submission_rate_limit_and_forged_id_rejection(fb_client, monkeypatch):
    monkeypatch.setattr(main, "FEEDBACK_HOURLY_LIMIT", 2)

    # Forged evaluation ID cannot insert arbitrary votes
    r1 = fb_client.post("/api/feedback", json=_vote_payload("forged-id-1"))
    assert r1.status_code == 404
    r2 = fb_client.post("/api/feedback", json=_vote_payload("forged-id-2"))
    assert r2.status_code == 404

    # 3rd attempt within the hour hits feedback rate limit
    r3 = fb_client.post("/api/feedback", json=_vote_payload("forged-id-3"))
    assert r3.status_code == 429


def test_consent_retention_and_complete_script_deletion(fb_client, monkeypatch):
    from pathlib import Path
    from services.storage import StorageError, list_votes

    # 1. Checkbox label describes local retention, not sending to Sarvam
    html = (Path(__file__).parent.parent / "static" / "index.html").read_text(encoding="utf-8")
    assert "Allow Hisab to retain the spoken explanation text locally" in html
    assert "Share the spoken text with Sarvam" not in html
    assert "Methodological note:" in html

    # 2. New scan never stores spoken script in SQLite before consent
    s_no_consent = fb_client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"output_language": "en-IN"},
    ).json()
    ev_row = get_evaluation(main.DB_PATH, s_no_consent["scan_id"])
    assert ev_row is not None
    assert ev_row["summary"] is None

    # 3. Vote without consent stores no script in DB or JSONL
    v1 = fb_client.post("/api/feedback", json=_vote_payload(s_no_consent["scan_id"], "A"))
    assert v1.status_code == 200
    votes = list_votes(main.DB_PATH)
    assert len(votes) == 1 and votes[0]["script"] is None
    assert s_no_consent["summary"] not in main.LOG.read_text(encoding="utf-8")

    # 4. Unvoted scan deletion completely removes evaluation row
    s_unvoted = fb_client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"output_language": "en-IN"},
    ).json()
    assert fb_client.delete(f"/api/scan/{s_unvoted['scan_id']}").status_code == 200
    assert get_evaluation(main.DB_PATH, s_unvoted["scan_id"]) is None

    # 5. Vote WITH consent stores script, and DELETE scrubs script from DB AND JSONL
    s_consented = fb_client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"output_language": "en-IN"},
    ).json()
    cid = s_consented["scan_id"]
    consented_payload = {**_vote_payload(cid, "B"), "share_script": True}
    assert fb_client.post("/api/feedback", json=consented_payload).status_code == 200

    votes_before = {v["evaluation_id"]: v for v in list_votes(main.DB_PATH)}
    assert votes_before[cid]["script"] == s_consented["summary"]
    assert s_consented["summary"] in main.LOG.read_text(encoding="utf-8")

    # Failed delete does NOT falsely report success
    monkeypatch.setattr(
        main,
        "scrub_jsonl_script",
        lambda *a, **k: (_ for _ in ()).throw(StorageError("disk full")),
    )
    failed_del = fb_client.delete(f"/api/scan/{cid}")
    assert failed_del.status_code == 503
    from services import storage as real_storage

    monkeypatch.setattr(main, "scrub_jsonl_script", real_storage.scrub_jsonl_script)

    # Real delete scrubs script from BOTH feedback_votes and results.jsonl
    ok_del = fb_client.delete(f"/api/scan/{cid}")
    assert ok_del.status_code == 200
    votes_after = {v["evaluation_id"]: v for v in list_votes(main.DB_PATH)}
    assert votes_after[cid]["script"] is None
    assert get_evaluation(main.DB_PATH, cid)["summary"] is None
    assert s_consented["summary"] not in main.LOG.read_text(encoding="utf-8")

    # Aggregate results never expose scripts
    agg = fb_client.get(
        "/api/results", headers={"X-Admin-Token": "admin-secret-token"}
    )
    assert agg.status_code == 200
    assert s_consented["summary"] not in agg.text

