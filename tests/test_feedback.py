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

    # Simulate server restart (in-memory cache cleared, SQLite retains counts)
    main.scans.clear()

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


def test_storage_update_evaluation_state_rowcount_and_conflict_outcomes(tmp_path):
    from services.storage import (
        AlreadyVotedError,
        ConcurrentStateChangeError,
        EvaluationNotFoundError,
        create_evaluation,
        record_vote,
        update_evaluation_state,
    )

    db = tmp_path / "race.db"
    with pytest.raises(EvaluationNotFoundError):
        update_evaluation_state(db, "missing-id", translation_ok=True)

    create_evaluation(
        db,
        evaluation_id="ev-1",
        created_at="2026-12-26T10:00:00+05:30",
        output_lang="od-IN",
        doc_lang="en-IN",
        models={"A": "bulbul:v4-flash", "B": "bulbul:v4-pro"},
        voices={"A": "ipsita_or_customer", "B": "model_default"},
        translation_ok=True,
    )
    new_v = update_evaluation_state(db, "ev-1", translation_ok=True, expected_version=0)
    assert new_v == 1

    # Stale expected_version raises ConcurrentStateChangeError
    with pytest.raises(ConcurrentStateChangeError):
        update_evaluation_state(db, "ev-1", translation_ok=True, expected_version=0)

    # Once voted, update_evaluation_state raises AlreadyVotedError (never silent no-op)
    record_vote(
        db,
        evaluation_id="ev-1",
        created_at="2026-12-26T10:01:00+05:30",
        winner="A",
        caught={"A": {"amount": True}, "B": {"amount": False}},
        ratings={},
        comment="",
        allowed_models=set(main.MODELS),
        allowed_languages=set(main.VOICE_CONFIG.keys()),
        expected_version=1,
    )
    with pytest.raises(AlreadyVotedError):
        update_evaluation_state(db, "ev-1", translation_ok=True)


def test_concurrent_vote_vs_correction_retry_and_delete_are_race_safe(
    fb_client, monkeypatch
):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from fastapi import HTTPException

    # --- A. Concurrent vote vs correction while correction is calling Mayura ---
    scan = fb_client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"output_language": "hi-IN"},
    ).json()
    sid = scan["scan_id"]
    orig_summary = main.scans[sid]["summary"]
    main.scans[sid]["audio"]["A"] = "cached-clip"

    in_translate = threading.Event()
    resume_translate = threading.Event()

    def slow_translate(path, body):
        in_translate.set()
        resume_translate.wait(timeout=5)
        return {"translated_text": "\n".join(body["input"].splitlines())}

    monkeypatch.setattr(main, "post", slow_translate)

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_corr = pool.submit(
            fb_client.post,
            "/api/correct",
            json={"scan_id": sid, "field": "total_amount", "value": 1555},
        )
        assert in_translate.wait(timeout=3)
        # Vote arrives and commits while correction is suspended in Mayura
        vote_res = fb_client.post("/api/feedback", json=_vote_payload(sid, "A"))
        assert vote_res.status_code == 200
        resume_translate.set()
        corr_res = fut_corr.result(timeout=5)

    # Vote won -> correction MUST fail with 409 and NOT mutate bill, count, summary, or audio
    assert corr_res.status_code == 409
    assert main.scans[sid]["bill"]["total_amount"] == 1100
    assert main.scans[sid].get("corrections", 0) == 0
    assert main.scans[sid]["summary"] == orig_summary

    # --- B. Concurrent vote vs translation retry on a fallback scan ---
    monkeypatch.setattr(
        main,
        "post",
        lambda path, body: (_ for _ in ()).throw(HTTPException(502, "Mayura down")),
    )
    fb_scan = fb_client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"output_language": "od-IN"},
    ).json()
    fsid = fb_scan["scan_id"]
    assert fb_scan["translation"]["fallback"] is True

    in_retry = threading.Event()
    vote_entered = threading.Event()
    finish_retry = threading.Event()

    def gated_retry_post(path, body):
        in_retry.set()
        finish_retry.wait(timeout=5)
        return {"translated_text": "\n".join(f"[od-IN] {ln}" for ln in body["input"].splitlines())}

    orig_ver_fn = main._current_state_version

    def tracked_ver_fn(scan_id: str):
        v = orig_ver_fn(scan_id)
        if scan_id == fsid:
            vote_entered.set()
        return v

    monkeypatch.setattr(main, "post", gated_retry_post)
    monkeypatch.setattr(main, "_current_state_version", tracked_ver_fn)

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_retry = pool.submit(
            fb_client.post, "/api/translate-retry", json={"scan_id": fsid}
        )
        assert in_retry.wait(timeout=3)
        # Concurrent vote enters while scan is still at version 0 (fallback)
        fut_vote = pool.submit(
            fb_client.post,
            "/api/feedback",
            json={**_vote_payload(fsid, "B"), "state_version": fb_scan["state_version"]},
        )
        assert vote_entered.wait(timeout=3)
        finish_retry.set()
        r_retry = fut_retry.result(timeout=5)
        r_vote = fut_vote.result(timeout=5)

    monkeypatch.setattr(main, "_current_state_version", orig_ver_fn)

    # Retry succeeds (200); concurrent vote against stale pre-retry state cannot also succeed!
    assert r_retry.status_code == 200
    assert r_vote.status_code in (400, 409)
    assert get_evaluation(main.DB_PATH, fsid)["voted"] == 0

    # --- C. Concurrent delete vs correction: no phantom in-memory resurrection ---
    in_corr2 = threading.Event()
    finish_corr2 = threading.Event()

    def gated_corr2_post(path, body):
        in_corr2.set()
        finish_corr2.wait(timeout=5)
        return {"translated_text": "\n".join(body["input"].splitlines())}

    monkeypatch.setattr(main, "post", gated_corr2_post)
    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_c2 = pool.submit(
            fb_client.post,
            "/api/correct",
            json={"scan_id": fsid, "field": "total_amount", "value": 999},
        )
        assert in_corr2.wait(timeout=3)
        del_res = fb_client.delete(f"/api/scan/{fsid}")
        assert del_res.status_code == 200
        finish_corr2.set()
        c2_res = fut_c2.result(timeout=5)

    assert c2_res.status_code == 404
    assert fsid not in main.scans
    assert get_evaluation(main.DB_PATH, fsid) is None


def test_versioned_privacy_migration_purges_legacy_scripts_is_idempotent_and_fails_closed(
    tmp_path, monkeypatch
):
    import json
    import sqlite3
    from services.storage import (
        CONSENT_POLICY_VERSION,
        MigrationError,
        PRIVACY_MIGRATION_VERSION,
        get_evaluation,
        list_votes,
        run_privacy_migrations,
    )

    legacy_db = tmp_path / "legacy.db"
    legacy_log = tmp_path / "legacy_results.jsonl"

    # Build a pre-R-03 fixture SQLite database containing legacy evaluations.summary and feedback_votes.script
    conn = sqlite3.connect(str(legacy_db))
    conn.execute(
        """
        CREATE TABLE evaluations (
            evaluation_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            output_lang TEXT NOT NULL,
            doc_lang TEXT NOT NULL,
            model_a TEXT NOT NULL,
            model_b TEXT,
            voice_a TEXT,
            voice_b TEXT,
            summary TEXT,
            voted INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE feedback_votes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            evaluation_id TEXT UNIQUE NOT NULL,
            created_at TEXT NOT NULL,
            output_lang TEXT NOT NULL,
            doc_lang TEXT NOT NULL,
            model_a TEXT NOT NULL,
            model_b TEXT NOT NULL,
            voice_a TEXT,
            voice_b TEXT,
            winner TEXT NOT NULL,
            caught_json TEXT NOT NULL,
            ratings_json TEXT NOT NULL,
            comment TEXT NOT NULL,
            script TEXT
        )
        """
    )
    conn.execute(
        """
        INSERT INTO evaluations VALUES (
            'old-ev-1', '2026-12-25T10:00:00+05:30', 'od-IN', 'en-IN',
            'bulbul:v4-flash', 'bulbul:v4-pro', 'ipsita_or_customer', 'model_default',
            'LEGACY UNCONSENTED SUMMARY 1234 RUPEES', 1
        )
        """
    )
    conn.execute(
        """
        INSERT INTO feedback_votes (
            evaluation_id, created_at, output_lang, doc_lang,
            model_a, model_b, voice_a, voice_b, winner,
            caught_json, ratings_json, comment, script
        ) VALUES (
            'old-ev-1', '2026-12-25T10:01:00+05:30', 'od-IN', 'en-IN',
            'bulbul:v4-flash', 'bulbul:v4-pro', 'ipsita_or_customer', 'model_default',
            'A', '{"A":{"amount":true},"B":{"amount":false}}', '{}',
            'clear audio', 'LEGACY SCRIPT UNDER AMBIGUOUS SARVAM CHECKBOX'
        )
        """
    )
    conn.commit()
    conn.close()

    # Build legacy results.jsonl with unconsented script + malformed line + clean aggregate fields
    legacy_log.write_text(
        json.dumps(
            {
                "evaluation_id": "old-ev-1",
                "lang": "od-IN",
                "models": {"A": "bulbul:v4-flash", "B": "bulbul:v4-pro"},
                "winner": "A",
                "caught": {"A": {"amount": True, "date": True, "names": False}, "B": {"amount": False, "date": False, "names": False}},
                "comment": "clear audio",
                "script": "LEGACY JSONL SCRIPT 1234 RUPEES",
            }
        )
        + "\n{corrupted json line with legacy text\n",
        encoding="utf-8",
    )

    # 1. Simulate failure during JSONL rewrite -> fail closed, schema_migrations NOT marked complete
    import services.storage as st

    orig_replace = st.os.replace
    monkeypatch.setattr(
        st.os,
        "replace",
        lambda *a, **k: (_ for _ in ()).throw(OSError("simulated atomic replace failure")),
    )
    with pytest.raises(MigrationError):
        run_privacy_migrations(legacy_db, legacy_log)

    check_conn = sqlite3.connect(str(legacy_db))
    mig_rows = check_conn.execute(
        "SELECT * FROM schema_migrations WHERE version = ?", (PRIVACY_MIGRATION_VERSION,)
    ).fetchall()
    check_conn.close()
    assert mig_rows == []

    # Endpoint access also fails closed (503) while migration is broken
    monkeypatch.setattr(main, "DB_PATH", legacy_db)
    monkeypatch.setattr(main, "LOG", legacy_log)
    monkeypatch.setattr(main, "ADMIN_TOKEN", "mig-admin")
    client_broken = TestClient(main.app, raise_server_exceptions=False)
    assert (
        client_broken.get("/api/results", headers={"X-Admin-Token": "mig-admin"}).status_code
        == 503
    )

    # Restore os.replace and run migration cleanly
    monkeypatch.setattr(st.os, "replace", orig_replace)
    applied_first = run_privacy_migrations(legacy_db, legacy_log)
    assert applied_first is True

    # Verify legacy evaluations.summary and feedback_votes.script are purged while aggregate vote stays
    ev_after = get_evaluation(legacy_db, "old-ev-1")
    assert ev_after["summary"] is None
    votes_after = list_votes(legacy_db)
    assert len(votes_after) == 1
    assert votes_after[0]["script"] is None
    assert votes_after[0]["winner"] == "A"
    assert votes_after[0]["comment"] == "clear audio"

    # Verify legacy JSONL script & corrupted line are removed while non-script vote fields remain
    log_lines = [ln for ln in legacy_log.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(log_lines) == 1
    parsed_log = json.loads(log_lines[0])
    assert "script" not in parsed_log
    assert parsed_log["winner"] == "A"

    # 2. Second migration run is an idempotent no-op
    applied_second = run_privacy_migrations(legacy_db, legacy_log)
    assert applied_second is False

    # 3. Post-migration new consented vote retains ONLY explicitly consented script (policy v2)
    monkeypatch.setattr(
        main,
        "extract",
        lambda name, data, mime, doc_lang="en-IN": SimpleNamespace(
            result={"provider": "TPCODL", "total_amount": 800, "due_date": "15 January 2027"},
            annotations={},
        ),
    )
    with TestClient(main.app) as live_client:
        s_new = live_client.post(
            "/api/scan",
            files={"file": ("bill.png", VALID_PNG, "image/png")},
            data={"output_language": "en-IN"},
        ).json()
        nid = s_new["scan_id"]
        v_new = live_client.post(
            "/api/feedback",
            json={**_vote_payload(nid, "B"), "share_script": True},
        )
        assert v_new.status_code == 200
        # Re-running migration does NOT wipe policy-v2 consented scripts!
        assert run_privacy_migrations(legacy_db, legacy_log) is False
        by_id = {v["evaluation_id"]: v for v in list_votes(legacy_db)}
        assert by_id[nid]["script"] == s_new["summary"]
        assert by_id["old-ev-1"]["script"] is None

        # Deleting post-migration scan scrubs its script from SQLite and JSONL
        assert live_client.delete(f"/api/scan/{nid}").status_code == 200
        by_id_del = {v["evaluation_id"]: v for v in list_votes(legacy_db)}
        assert by_id_del[nid]["script"] is None
        assert s_new["summary"] not in legacy_log.read_text(encoding="utf-8")



