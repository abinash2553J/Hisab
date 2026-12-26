import base64
import io
import os
import struct
import wave
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

os.environ.setdefault("SARVAM_API_KEY", "test-key")
import main
from services.audio_utils import (
    AudioValidationError,
    combine_wav_chunks,
    decode_and_validate_wav,
)
from services.storage import StorageError
from services.upload_validator import (
    MAX_IMAGE_DIM,
    MAX_UPLOAD_BYTES,
    UploadValidationError,
    validate_upload_bytes,
)
from tests.helpers import VALID_JPEG, VALID_PNG, make_png_bytes, make_wav_b64


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "hisab.db")
    monkeypatch.setattr(main, "LOG", tmp_path / "results.jsonl")
    main.used.clear()
    main.scans.clear()
    captured = {}

    def fake_extract(name, data, mime, document_language="en-IN"):
        captured["name"] = name
        captured["mime"] = mime
        captured["size"] = len(data)
        return SimpleNamespace(
            result={"provider": "TPCODL", "total_amount": 500, "due_date": "20 January 2027"},
            annotations={},
        )

    monkeypatch.setattr(main, "extract", fake_extract)
    c = TestClient(main.app)
    c.captured = captured
    return c


def test_empty_upload_rejected(client):
    res = client.post(
        "/api/scan",
        files={"file": ("bill.jpg", b"", "image/jpeg")},
        data={"output_language": "en-IN"},
    )
    assert res.status_code == 400
    assert "empty" in res.json()["detail"].lower()


def test_oversized_upload_returns_413(client):
    big = VALID_PNG + (b"\x00" * (MAX_UPLOAD_BYTES + 10))
    res = client.post(
        "/api/scan",
        files={"file": ("bill.png", big, "image/png")},
        data={"output_language": "en-IN"},
    )
    assert res.status_code == 413


@pytest.mark.parametrize(
    "bad_bytes",
    [
        b"fake-image",
        b"<html><script>alert(1)</script></html>",
        b"%PDF-1.4 unsupported document here",
        b"\x89PNG\r\n\x1a\ntruncated",
        b"\xff\xd8\xff\xe0\x00\x10JFIFtruncated",
        VALID_PNG[:-10],
    ],
)
def test_malformed_or_unsupported_files_rejected_ignoring_client_mime(client, bad_bytes):
    res = client.post(
        "/api/scan",
        files={"file": ("../../etc/passwd.jpg", bad_bytes, "image/jpeg")},
        data={"output_language": "en-IN"},
    )
    assert res.status_code == 400


def test_disguised_filename_and_mime_sanitized_from_actual_magic_bytes(client):
    # PNG bytes sent with .exe filename and wrong MIME are detected as image/png -> bill.png
    res = client.post(
        "/api/scan",
        files={"file": ("../evil.exe", VALID_PNG, "application/octet-stream")},
        data={"output_language": "en-IN"},
    )
    assert res.status_code == 200
    assert client.captured["name"] == "bill.png"
    assert client.captured["mime"] == "image/png"

    res_jpg = client.post(
        "/api/scan",
        files={"file": ("photo.png", VALID_JPEG, "image/png")},
        data={"output_language": "en-IN"},
    )
    assert res_jpg.status_code == 200
    assert client.captured["name"] == "bill.jpg"
    assert client.captured["mime"] == "image/jpeg"


def test_excessive_image_dimensions_rejected():
    # Craft PNG header claiming 9000x9000 (> MAX_IMAGE_DIM 8192 and > 25 MP)
    import zlib

    ihdr = struct.pack(">IIBBBBB", MAX_IMAGE_DIM + 100, MAX_IMAGE_DIM + 100, 8, 2, 0, 0, 0)
    crc = zlib.crc32(b"IHDR" + ihdr) & 0xFFFFFFFF
    bad_png = (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I4s", len(ihdr), b"IHDR")
        + ihdr
        + struct.pack(">I", crc)
        + b"\x00" * 32
    )
    with pytest.raises(UploadValidationError):
        validate_upload_bytes(bad_png)


def test_wav_validation_and_incompatible_parameter_normalization():
    # Chunk 1: 22050 Hz, mono, 16-bit; Chunk 2: 16000 Hz, stereo, 8-bit
    c1 = make_wav_b64(rate=22050, channels=1, width=2, frames=100)
    c2 = make_wav_b64(rate=16000, channels=2, width=1, frames=80)
    merged = combine_wav_chunks([c1, c2])
    params, frames = decode_and_validate_wav(merged)
    assert params == (1, 2, 22050)
    # 100 frames + resampled ~110 frames -> > 100 frames of 2-byte mono PCM
    assert len(frames) > 200 and len(frames) % 2 == 0


@pytest.mark.parametrize(
    "bad_b64",
    [
        "",
        "   ",
        "not-valid-base64!!!",
        base64.b64encode(b"not a wav file at all").decode(),
    ],
)
def test_wav_rejects_absent_invalid_base64_and_non_wav(bad_b64):
    with pytest.raises(AudioValidationError):
        decode_and_validate_wav(bad_b64)


def test_speak_handles_malformed_tts_responses_gracefully(monkeypatch):
    monkeypatch.setattr(main, "post", lambda path, body: {"audios": []})
    res = main.speak_model("Hello world.", "en-IN", "bulbul:v4-flash")
    assert res["status"] == "failed"
    assert res["audio"] is None

    monkeypatch.setattr(main, "post", lambda path, body: {"audios": ["bad_base64***"]})
    res2 = main.speak_model("Hello world.", "en-IN", "bulbul:v4-pro")
    assert res2["status"] == "failed"


def test_error_handling_covers_auth_rate_limit_timeout_and_hides_secrets(monkeypatch, capsys):
    secret_key = "sk-live-super-secret-sarvam-key"
    monkeypatch.setattr(main, "KEY", secret_key)

    class FakeResp:
        def __init__(self, code, body=None, text=""):
            self.status_code = code
            self._body = body if body is not None else {}
            self.text = text
            self.headers = {"x-request-id": "req-999"}

        def json(self):
            if isinstance(self._body, Exception):
                raise self._body
            return self._body

    # 1. Auth error (401)
    monkeypatch.setattr(
        main.httpx,
        "post",
        lambda *a, **k: FakeResp(401, {"error": f"Invalid key {secret_key}"}),
    )
    with pytest.raises(HTTPException) as e401:
        main.post("translate", {"input": "secret bill 9999"})
    assert e401.value.status_code == 502
    assert secret_key not in str(e401.value.detail)

    # 2. Upstream rate limit (429)
    monkeypatch.setattr(main.httpx, "post", lambda *a, **k: FakeResp(429))
    with pytest.raises(HTTPException) as e429:
        main.post("translate", {"input": "hello"})
    assert e429.value.status_code == 429

    # 3. Timeout -> 504
    def raise_timeout(*a, **k):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(main.httpx, "post", raise_timeout)
    with pytest.raises(HTTPException) as e504:
        main.post("text-to-speech", {"text": "hello"})
    assert e504.value.status_code == 504

    # 4. Missing API key -> 503
    monkeypatch.setattr(main, "KEY", "")
    with pytest.raises(HTTPException) as e503:
        main.post("translate", {"input": "hello"})
    assert e503.value.status_code == 503

    logged = capsys.readouterr().out
    assert secret_key not in logged
    assert "9999" not in logged


def test_database_failure_returns_safe_503(client, monkeypatch):
    def broken_rate_limit(*a, **k):
        raise StorageError("sqlite disk I/O error /secret/path")

    monkeypatch.setattr(main, "consume_rate_limit", broken_rate_limit)
    res = client.post(
        "/api/scan",
        files={"file": ("bill.png", VALID_PNG, "image/png")},
        data={"output_language": "en-IN"},
    )
    assert res.status_code == 503
    assert "/secret/path" not in res.text
