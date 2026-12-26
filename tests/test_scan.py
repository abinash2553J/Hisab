import os
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("SARVAM_API_KEY", "test-key")
import main
from tests.helpers import VALID_PNG


@pytest.fixture
def scan_env(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "hisab.db")
    monkeypatch.setattr(main, "LOG", tmp_path / "results.jsonl")
    monkeypatch.setattr(main, "TTS_MODELS", ["bulbul:v4-flash", "bulbul:v4-pro"])
    main.scans.clear()

    state = {"extract_calls": [], "translate_calls": [], "speak_calls": []}

    def fake_extract(name, data, mime, document_language="en-IN"):
        state["extract_calls"].append((name, mime, document_language))
        if document_language == "od-IN":
            return SimpleNamespace(
                result={
                    "provider": "ଟାଟା ପାୱାର ଓଡ଼ିଶା",
                    "total_amount": 980,
                    "due_date": "15 January 2027",
                    "charges": [{"description": "ସ୍ଥାୟୀ ଶୁଳ୍କ", "amount": 980, "kind": "basic"}],
                },
                annotations={},
            )
        return SimpleNamespace(
            result={
                "provider": "TPCODL",
                "total_amount": 1500,
                "due_date": "20 January 2027",
                "charges": [
                    {"description": "Fixed charge", "amount": 100, "kind": "basic"},
                    {"description": "Energy charge", "amount": 1400, "kind": "usage"},
                ],
            },
            annotations={},
        )

    def fake_post(path, body):
        assert path == "translate"
        state["translate_calls"].append(body)
        target = body["target_language_code"]
        lines = body["input"].splitlines()
        return {"translated_text": "\n".join(f"[{target}] {ln}" for ln in lines)}

    def fake_speak(text, lang, model):
        state["speak_calls"].append((text, lang, model))
        return "UklGRg=="

    monkeypatch.setattr(main, "extract", fake_extract)
    monkeypatch.setattr(main, "post", fake_post)
    monkeypatch.setattr(main, "speak", fake_speak)
    client = TestClient(main.app)
    return client, state


@pytest.mark.parametrize("out_lang", ["en-IN", "hi-IN", "od-IN"])
def test_all_three_output_languages_succeed_and_generate_both_voices(scan_env, out_lang):
    client, state = scan_env
    res = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"output_language": out_lang, "document_language": "en-IN"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["output_language"] == out_lang
    assert body["document_language"] == "en-IN"
    assert body["math"]["verification"] == "MATCH"
    assert body["voice_lab"] is True

    if out_lang == "en-IN":
        assert state["translate_calls"] == []
    else:
        assert any(c["target_language_code"] == out_lang for c in state["translate_calls"])

    voices = client.post("/api/voices", json={"scan_id": body["scan_id"]})
    assert voices.status_code == 200
    v_body = voices.json()["voices"]
    assert v_body["A"]["status"] == "success"
    assert v_body["B"]["status"] == "success"
    called_models = {m for (_, l, m) in state["speak_calls"] if l == out_lang}
    assert called_models == {"bulbul:v4-flash", "bulbul:v4-pro"}


def test_english_bill_to_odia_explanation_and_odia_bill_to_english_explanation(scan_env):
    client, state = scan_env

    # 1. English bill -> Odia explanation
    r1 = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"document_language": "en-IN", "output_language": "od-IN"},
    )
    assert r1.status_code == 200
    assert state["extract_calls"][-1][2] == "en-IN"
    assert "[od-IN]" in r1.json()["summary"]

    # 2. Odia bill -> English explanation
    state["translate_calls"].clear()
    r2 = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"document_language": "od-IN", "output_language": "en-IN"},
    )
    assert r2.status_code == 200
    assert state["extract_calls"][-1][2] == "od-IN"
    assert len(state["translate_calls"]) >= 1
    assert state["translate_calls"][-1]["source_language_code"] == "od-IN"
    assert state["translate_calls"][-1]["target_language_code"] == "en-IN"
    assert "[en-IN]" in r2.json()["summary"]


def test_end_to_end_sample_bill_fixture_and_phase4_ui_elements(scan_env, monkeypatch):
    from pathlib import Path
    from tests.helpers import make_wav_b64

    client, _ = scan_env
    monkeypatch.setattr(main, "ADMIN_TOKEN", "e2e-admin-secret")
    wav_b64 = make_wav_b64()
    monkeypatch.setattr(main, "speak", lambda text, lang, model: wav_b64)

    app_html = client.get("/app").text
    for expected_id in (
        'id="doc-lang"',
        'id="lang"',
        'id="math-section"',
        'id="math-card"',
        'class="indicator-legend"',
        'id="caught-a-clarity"',
        'id="caught-b-clarity"',
    ):
        assert expected_id in app_html
    assert 'href="/api/results"' not in app_html
    assert 'href="/api/results"' not in client.get("/").text

    fixture_bytes = (Path(__file__).parent / "fixtures" / "sample_bill_en.png").read_bytes()
    scan_res = client.post(
        "/api/scan",
        files={"file": ("sample_bill_en.png", fixture_bytes, "image/png")},
        data={"document_language": "en-IN", "output_language": "od-IN"},
    )
    assert scan_res.status_code == 200
    scan_data = scan_res.json()
    assert scan_data["math"]["verification"] == "MATCH"

    voices_res = client.post("/api/voices", json={"scan_id": scan_data["scan_id"]})
    assert voices_res.status_code == 200
    assert voices_res.json()["voices"]["A"]["status"] == "success"
    assert voices_res.json()["voices"]["B"]["status"] == "success"

    fb_res = client.post(
        "/api/feedback",
        json={
            "scan_id": scan_data["scan_id"],
            "winner": "B",
            "caught": {
                "A": {"amount": True, "date": True, "names": False, "clarity": True},
                "B": {"amount": True, "date": True, "names": True, "clarity": True},
            },
            "comment": "Clear Odia explanation",
            "share_script": False,
        },
    )
    assert fb_res.status_code == 200
    assert set(fb_res.json()["models"].values()) == {"bulbul:v4-flash", "bulbul:v4-pro"}

    admin_res = client.get("/api/results", headers={"X-Admin-Token": "e2e-admin-secret"})
    assert admin_res.status_code == 200


@pytest.mark.parametrize("failure_mode", ["429", "timeout", "empty"])
def test_mayura_failure_returns_bill_with_english_fallback_and_blocks_misleading_vote(
    scan_env, monkeypatch, failure_mode
):
    from fastapi import HTTPException

    client, state = scan_env

    def failing_post(path, body):
        assert path == "translate"
        if failure_mode == "429":
            raise HTTPException(429, "AI service is busy right now.")
        if failure_mode == "timeout":
            raise HTTPException(504, "The AI service timed out.")
        return {"translated_text": "   "}

    monkeypatch.setattr(main, "post", failing_post)

    res = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"document_language": "en-IN", "output_language": "od-IN"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["bill"]["total_amount"] == 1500
    assert body["math"]["verification"] == "MATCH"
    assert body["output_language"] == "od-IN"
    assert body["effective_language"] == "en-IN"
    assert body["translation"]["status"] == "fallback"
    assert body["translation"]["fallback"] is True
    assert body["voice_lab"] is False

    # Fallback TTS uses en-IN language code (never speaks English text through Odia persona)
    sp = client.post("/api/speak", json={"scan_id": body["scan_id"], "label": "A"})
    assert sp.status_code == 200
    assert state["speak_calls"][-1][1] == "en-IN"

    # Voice Lab vote is rejected while fallback is active so it cannot record English audio as Odia
    bad_vote = client.post(
        "/api/feedback",
        json={
            "scan_id": body["scan_id"],
            "winner": "A",
            "caught": {
                "A": {"amount": True, "date": True, "names": True, "clarity": True},
                "B": {"amount": False, "date": False, "names": False, "clarity": False},
            },
            "comment": "",
            "share_script": False,
        },
    )
    assert bad_vote.status_code == 400

    # Retrying translation once Mayura recovers restores Odia summary and unlocks Voice Lab
    monkeypatch.setattr(
        main,
        "post",
        lambda path, body: {"translated_text": "\n".join(f"[od-IN] {ln}" for ln in body["input"].splitlines())},
    )
    retry = client.post("/api/translate-retry", json={"scan_id": body["scan_id"]})
    assert retry.status_code == 200
    r_body = retry.json()
    assert r_body["effective_language"] == "od-IN"
    assert r_body["translation"]["fallback"] is False
    assert r_body["voice_lab"] is True
    assert "[od-IN]" in r_body["summary"]


def test_atomic_correction_rolls_back_on_db_errors_and_rejects_malformed_dates(
    scan_env, monkeypatch
):
    from fastapi import HTTPException
    from services.storage import StorageError

    client, _ = scan_env
    scan = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"document_language": "en-IN", "output_language": "hi-IN"},
    ).json()
    scan_id = scan["scan_id"]
    client.post("/api/speak", json={"scan_id": scan_id, "label": "A"})
    assert "A" in main.scans[scan_id]["audio"]
    orig_summary = main.scans[scan_id]["summary"]

    # 1. Invalid due date string rejected without mutation or consuming limit
    bad_date = client.post(
        "/api/correct",
        json={"scan_id": scan_id, "field": "due_date", "value": "not-a-valid-date"},
    )
    assert bad_date.status_code == 400
    assert main.scans[scan_id]["bill"]["due_date"] == "20 January 2027"
    assert main.scans[scan_id].get("corrections", 0) == 0
    assert "A" in main.scans[scan_id]["audio"]

    from services import storage as real_storage

    # 2. DB read failure when checking vote status fails closed (503) without mutation
    monkeypatch.setattr(
        main,
        "get_evaluation",
        lambda *a, **k: (_ for _ in ()).throw(StorageError("db read down")),
    )
    db_read_err = client.post(
        "/api/correct",
        json={"scan_id": scan_id, "field": "total_amount", "value": 1600},
    )
    assert db_read_err.status_code == 503
    assert main.scans[scan_id]["bill"]["total_amount"] == 1500
    assert main.scans[scan_id].get("corrections", 0) == 0
    assert "A" in main.scans[scan_id]["audio"]

    monkeypatch.setattr(main, "get_evaluation", real_storage.get_evaluation)

    # 3. DB write failure leaves live in-memory bill, correction count, summary, and audio cache intact
    monkeypatch.setattr(
        main,
        "update_evaluation_state",
        lambda *a, **k: (_ for _ in ()).throw(StorageError("db write down")),
    )
    db_write_err = client.post(
        "/api/correct",
        json={"scan_id": scan_id, "field": "total_amount", "value": 1600},
    )
    assert db_write_err.status_code == 503
    assert main.scans[scan_id]["bill"]["total_amount"] == 1500
    assert main.scans[scan_id]["summary"] == orig_summary
    assert main.scans[scan_id].get("corrections", 0) == 0
    assert "A" in main.scans[scan_id]["audio"]

    # 4. Restore DB write, but simulate Mayura outage during correction -> atomic fallback without mislabeling
    monkeypatch.setattr(main, "update_evaluation_state", real_storage.update_evaluation_state)
    monkeypatch.setattr(
        main,
        "post",
        lambda path, body: (_ for _ in ()).throw(HTTPException(502, "Mayura down")),
    )
    corr_fallback = client.post(
        "/api/correct",
        json={"scan_id": scan_id, "field": "due_date", "value": "2027-01-25"},
    )
    assert corr_fallback.status_code == 200
    cb = corr_fallback.json()
    assert cb["bill"]["due_date"] == "2027-01-25"
    assert cb["effective_language"] == "en-IN"
    assert cb["translation"]["fallback"] is True
    assert cb["voice_lab"] is False
    assert main.scans[scan_id]["corrections"] == 1
    assert main.scans[scan_id]["audio"] == {}


def test_full_language_fallback_matrix_never_mislabels_mixed_indic_as_english(
    scan_env, monkeypatch
):
    from fastapi import HTTPException

    client, state = scan_env

    def rich_extract(name, data, mime, document_language="en-IN"):
        if document_language == "od-IN":
            return SimpleNamespace(
                result={
                    "provider": "ଟାଟା ପାୱାର ଓଡ଼ିଶା",
                    "total_amount": 980,
                    "due_date": "15 January 2027",
                    "charges": [{"description": "ସ୍ଥାୟୀ ଶୁଳ୍କ", "amount": 980, "kind": "basic"}],
                },
                annotations={},
            )
        if document_language == "hi-IN":
            return SimpleNamespace(
                result={
                    "provider": "उत्तर प्रदेश पावर कॉर्पोरेशन",
                    "total_amount": 1120,
                    "due_date": "18 January 2027",
                    "charges": [{"description": "स्थायी शुल्क", "amount": 1120, "kind": "basic"}],
                },
                annotations={},
            )
        if document_language == "auto":
            return SimpleNamespace(
                result={
                    "provider": "ଟାଟା ପାୱାର / टाटा पावर",
                    "total_amount": 760,
                    "due_date": "22 January 2027",
                    "charges": [{"description": "ସ୍ଥାୟୀ ଶୁଳ୍କ / शुल्क", "amount": 760, "kind": "basic"}],
                },
                annotations={},
            )
        return SimpleNamespace(
            result={
                "provider": "TPCODL",
                "total_amount": 1500,
                "due_date": "20 January 2027",
                "charges": [{"description": "Energy charge", "amount": 1500, "kind": "usage"}],
            },
            annotations={},
        )

    monkeypatch.setattr(main, "extract", rich_extract)

    # 1. Success cases across Hindi/Odia/English pairs
    for doc_l, out_l in [("en-IN", "hi-IN"), ("hi-IN", "en-IN"), ("od-IN", "en-IN")]:
        ok = client.post(
            "/api/scan",
            files={"file": ("bill.png", VALID_PNG, "image/png")},
            data={"document_language": doc_l, "output_language": out_l},
        )
        assert ok.status_code == 200
        b = ok.json()
        assert b["effective_language"] == out_l
        assert b["audio_language"] == out_l
        assert b["audio_available"] is True
        assert b["voice_lab"] is True

    # 2. Failure cases:
    monkeypatch.setattr(
        main,
        "post",
        lambda path, body: (_ for _ in ()).throw(HTTPException(502, "Mayura down")),
    )

    # 2a. English document -> Hindi/Odia output on Mayura failure: pure English text -> truthful en-IN audio fallback
    for out_l in ("od-IN", "hi-IN"):
        r_en = client.post(
            "/api/scan",
            files={"file": ("bill.png", VALID_PNG, "image/png")},
            data={"document_language": "en-IN", "output_language": out_l},
        ).json()
        assert r_en["effective_language"] == "en-IN"
        assert r_en["audio_language"] == "en-IN"
        assert r_en["audio_available"] is True
        assert r_en["voice_lab"] is False
        state["speak_calls"].clear()
        v_en = client.post("/api/voices", json={"scan_id": r_en["scan_id"]})
        assert v_en.status_code == 200
        assert {l for (_, l, _) in state["speak_calls"]} == {"en-IN"}
        assert {m for (_, _, m) in state["speak_calls"]} == {"bulbul:v4-flash", "bulbul:v4-pro"}

    # 2b. Odia, Hindi, and mixed Indic documents -> English output on Mayura failure:
    # NEVER claim pure en-IN, NEVER send mixed script to English TTS, pause TTS & Voice Lab!
    for doc_l in ("od-IN", "hi-IN", "auto"):
        state["speak_calls"].clear()
        r_mix = client.post(
            "/api/scan",
            files={"file": ("bill.png", VALID_PNG, "image/png")},
            data={"document_language": doc_l, "output_language": "en-IN"},
        )
        assert r_mix.status_code == 200
        mb = r_mix.json()
        assert mb["effective_language"] == "mixed"
        assert mb["audio_language"] is None
        assert mb["audio_available"] is False
        assert mb["voice_lab"] is False
        assert mb["translation"]["status"] == "fallback_mixed"

        sp_blocked = client.post("/api/speak", json={"scan_id": mb["scan_id"], "label": "A"})
        assert sp_blocked.status_code == 409
        v_blocked = client.post("/api/voices", json={"scan_id": mb["scan_id"]}).json()
        assert v_blocked["audio_available"] is False
        assert v_blocked["voices"]["A"]["status"] == "failed"
        assert state["speak_calls"] == []


def test_translation_retry_is_idempotent_quota_bounded_and_fails_closed(
    scan_env, monkeypatch
):
    from fastapi import HTTPException
    from services.storage import StorageError

    client, state = scan_env

    # 1. Already-translated scan -> retry is an idempotent no-op (zero extra Mayura calls)
    state["translate_calls"].clear()
    ok_scan = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"document_language": "en-IN", "output_language": "hi-IN"},
    ).json()
    calls_after_scan = len(state["translate_calls"])
    assert calls_after_scan >= 1

    noop_retry = client.post("/api/translate-retry", json={"scan_id": ok_scan["scan_id"]})
    assert noop_retry.status_code == 200
    assert noop_retry.json()["reused"] is True
    assert len(state["translate_calls"]) == calls_after_scan

    # 2. Per-scan retry limit enforced across restarts
    monkeypatch.setattr(main, "TRANSLATE_RETRY_PER_SCAN_LIMIT", 2)
    monkeypatch.setattr(main, "TRANSLATE_RETRY_HOURLY_IP_LIMIT", 10)
    fail_calls = []

    def always_fail_post(path, body):
        fail_calls.append(body)
        raise HTTPException(502, "Mayura down")

    monkeypatch.setattr(main, "post", always_fail_post)
    fb_scan = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"document_language": "en-IN", "output_language": "od-IN"},
    ).json()
    fsid = fb_scan["scan_id"]
    fail_calls.clear()

    # Attempt 1 & 2 reach Mayura and return 502
    assert client.post("/api/translate-retry", json={"scan_id": fsid}).status_code == 502
    assert client.post("/api/translate-retry", json={"scan_id": fsid}).status_code == 502
    assert len(fail_calls) == 2

    # Attempt 3 is blocked by SQLite per-scan retry budget (429) without calling Mayura
    r_cap = client.post("/api/translate-retry", json={"scan_id": fsid})
    assert r_cap.status_code == 429
    assert len(fail_calls) == 2

    # 3. Per-IP retry budget enforced across scans
    monkeypatch.setattr(main, "TRANSLATE_RETRY_PER_SCAN_LIMIT", 5)
    monkeypatch.setattr(main, "TRANSLATE_RETRY_HOURLY_IP_LIMIT", 3)  # 2 already used above!
    fb_scan2 = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"document_language": "en-IN", "output_language": "od-IN"},
    ).json()
    assert client.post("/api/translate-retry", json={"scan_id": fb_scan2["scan_id"]}).status_code == 502
    # Next retry from same IP exceeds hourly IP budget of 3 -> 429
    assert client.post("/api/translate-retry", json={"scan_id": fb_scan2["scan_id"]}).status_code == 429

    # 4. Retry after vote is rejected (409)
    vote_ok = client.post(
        "/api/feedback",
        json={
            "scan_id": ok_scan["scan_id"],
            "winner": "A",
            "caught": {
                "A": {"amount": True, "date": True, "names": True, "clarity": True},
                "B": {"amount": False, "date": False, "names": False, "clarity": False},
            },
            "comment": "",
            "share_script": False,
        },
    )
    assert vote_ok.status_code == 200
    assert client.post("/api/translate-retry", json={"scan_id": ok_scan["scan_id"]}).status_code == 409

    # 5. Rate-limit storage failure fails closed with safe 503
    monkeypatch.setattr(
        main,
        "consume_rate_limits",
        lambda *a, **k: (_ for _ in ()).throw(StorageError("sqlite locked")),
    )
    assert client.post("/api/translate-retry", json={"scan_id": fb_scan2["scan_id"]}).status_code == 503



