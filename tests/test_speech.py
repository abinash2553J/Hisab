import base64
import io
import os
import wave

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("SARVAM_API_KEY", "test-key")
import main
from tests.helpers import VALID_PNG


def _make_wav_b64(rate: int = 22050, channels: int = 1, width: int = 2, frames: int = 40) -> str:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(b"\x00" * (frames * channels * width))
    return base64.b64encode(buf.getvalue()).decode()


def test_both_bulbul_v4_models_retained():
    assert main.MODELS == ["bulbul:v4-flash", "bulbul:v4-pro"]
    for lang in ("en-IN", "hi-IN", "od-IN"):
        assert set(main.VOICE_CONFIG[lang].keys()) == set(main.MODELS)


def test_odia_voice_config_never_uses_hindi_persona():
    for model in main.MODELS:
        speaker = main.resolve_speaker("od-IN", model)
        assert speaker is None or "_hi_" not in speaker
    assert main.resolve_speaker("od-IN", "bulbul:v4-flash") == "ipsita_or_customer"

    bad_cfg = {
        "od-IN": {
            "bulbul:v4-flash": "aparna_hi_customer",
            "bulbul:v4-pro": None,
        }
    }
    with pytest.raises(ValueError, match="Hindi persona"):
        main.validate_voice_config(bad_cfg)


def test_odia_tts_payload_per_model(monkeypatch):
    payloads = []
    wav_b64 = _make_wav_b64()

    def fake_post(path, body):
        assert path == "text-to-speech"
        payloads.append(body)
        return {"audios": [wav_b64]}

    monkeypatch.setattr(main, "post", fake_post)
    odia_text = "ମୋଟ ଦେୟ ରାଶି 1234 ଟଙ୍କା ଅଟେ।"

    out_flash = main.speak_model(odia_text, "od-IN", "bulbul:v4-flash")
    out_pro = main.speak_model(odia_text, "od-IN", "bulbul:v4-pro")

    assert out_flash["status"] == "success" and out_flash["audio"]
    assert out_pro["status"] == "success" and out_pro["audio"]
    assert payloads[0]["speaker"] == "ipsita_or_customer"
    assert payloads[0]["language_code"] == "od-IN"
    assert "speaker" not in payloads[1]
    assert payloads[1]["language_code"] == "od-IN"


def test_independent_tts_flash_fails_pro_succeeds_and_vice_versa(monkeypatch):
    wav_b64 = _make_wav_b64()

    # Case 1: Flash fails, Pro succeeds
    monkeypatch.setattr(
        main,
        "speak",
        lambda text, lang, model: (_ for _ in ()).throw(RuntimeError("flash down"))
        if model == "bulbul:v4-flash"
        else wav_b64,
    )
    res1 = main.generate_voice_outputs("Total is 500 rupees.", "en-IN", main.MODELS)
    by_m1 = {r["model"]: r for r in res1}
    assert by_m1["bulbul:v4-flash"] == {
        "model": "bulbul:v4-flash",
        "status": "failed",
        "audio": None,
        "error": "Audio generation temporarily unavailable",
    }
    assert by_m1["bulbul:v4-pro"] == {
        "model": "bulbul:v4-pro",
        "status": "success",
        "audio": wav_b64,
    }

    # Case 2: Pro fails, Flash succeeds
    monkeypatch.setattr(
        main,
        "speak",
        lambda text, lang, model: (_ for _ in ()).throw(RuntimeError("pro down"))
        if model == "bulbul:v4-pro"
        else wav_b64,
    )
    res2 = main.generate_voice_outputs("Total is 500 rupees.", "en-IN", main.MODELS)
    by_m2 = {r["model"]: r for r in res2}
    assert by_m2["bulbul:v4-flash"]["status"] == "success"
    assert by_m2["bulbul:v4-pro"]["status"] == "failed"
    assert by_m2["bulbul:v4-pro"]["audio"] is None


def test_voices_endpoint_preserves_blind_labels_on_partial_and_total_failure(monkeypatch, tmp_path):
    from types import SimpleNamespace

    monkeypatch.setattr(main, "DB_PATH", tmp_path / "hisab.db")
    main.used.clear()
    main.scans.clear()
    monkeypatch.setattr(main, "TTS_MODELS", ["bulbul:v4-flash", "bulbul:v4-pro"])
    monkeypatch.setattr(
        main,
        "extract",
        lambda name, data, mime, doc_lang="en-IN": SimpleNamespace(
            result={"provider": "TPCODL", "total_amount": 750, "due_date": "15 January 2027"},
            annotations={},
        ),
    )
    client = TestClient(main.app)
    scan_res = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"output_language": "en-IN"},
    )
    assert scan_res.status_code == 200
    scan_body = scan_res.json()
    scan_id = scan_body["scan_id"]

    # Partial failure: Flash fails, Pro succeeds
    wav_b64 = _make_wav_b64()
    monkeypatch.setattr(
        main,
        "speak",
        lambda text, lang, model: (_ for _ in ()).throw(RuntimeError("flash error"))
        if model == "bulbul:v4-flash"
        else wav_b64,
    )
    v_res = client.post("/api/voices", json={"scan_id": scan_id})
    assert v_res.status_code == 200
    assert "bulbul" not in v_res.text.lower()
    voices = v_res.json()["voices"]
    statuses = {voices["A"]["status"], voices["B"]["status"]}
    assert statuses == {"success", "failed"}

    # Total TTS failure still leaves scan summary intact
    main.scans[scan_id]["audio"].clear()
    monkeypatch.setattr(
        main,
        "speak",
        lambda text, lang, model: (_ for _ in ()).throw(RuntimeError("both down")),
    )
    v_both_fail = client.post("/api/voices", json={"scan_id": scan_id})
    assert v_both_fail.status_code == 200
    for lbl in ("A", "B"):
        assert v_both_fail.json()["voices"][lbl]["status"] == "failed"
    assert "750 rupees" in scan_body["summary"]
