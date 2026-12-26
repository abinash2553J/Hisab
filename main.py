import base64, csv, datetime, inspect, io, json, os, random, re, secrets, textwrap, threading, time, uuid, wave, weakref
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sarvamai import SarvamAI
from billing import (
    check_total,
    compare_bills,
    days_left,
    parse_unambiguous_date,
    to_decimal,
    verify_bill,
)
from services.audio_utils import AudioValidationError, combine_wav_chunks
from services.bill_extractor import (
    assess_confidence,
    build_summary_segments,
    confidence_tier,
    evaluate_reconciliation,
    interpret_usage,
    normalize_bill,
)
from services.config import ConfigError, DEFAULT_MODELS, load_settings, parse_tts_models
from services.storage import (
    AlreadyVotedError,
    CONSENT_POLICY_VERSION,
    ConcurrentStateChangeError,
    DuplicateVoteError,
    EvaluationNotFoundError,
    MigrationError,
    StorageError,
    consume_rate_limit,
    consume_rate_limits,
    create_evaluation,
    delete_evaluation,
    get_evaluation,
    init_db,
    list_votes,
    record_vote,
    run_privacy_migrations,
    scrub_jsonl_script,
    update_evaluation_state,
)
from services.upload_validator import MAX_UPLOAD_BYTES, UploadValidationError, validate_upload_bytes

ROOT = Path(__file__).parent
STATIC_DIR = ROOT / "static"
LOG = ROOT / "results.jsonl"
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))

MODELS = list(DEFAULT_MODELS)
_SETTINGS = load_settings(ROOT, apply_dotenv_to_process=True)
DB_PATH = _SETTINGS["db_path"]
KEY = _SETTINGS["sarvam_api_key"]
ADMIN_TOKEN = _SETTINGS["admin_token"]
TTS_MODELS = _SETTINGS["tts_models"]
def _ensure_storage_migrated() -> None:
    try:
        run_privacy_migrations(DB_PATH, LOG)
    except (MigrationError, StorageError) as exc:
        print("privacy_migration_error", type(exc).__name__)
        raise HTTPException(
            503, "Storage migration is unavailable. Service cannot access evaluation records."
        )


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    # Fail closed on startup if required privacy migration cannot complete.
    run_privacy_migrations(DB_PATH, LOG)
    yield


client = SarvamAI(api_subscription_key=KEY)
app = FastAPI(lifespan=_lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

VOICE_CONFIG: dict[str, dict[str, str | None]] = {
    "en-IN": {
        "bulbul:v4-flash": "simran_en_customer",
        "bulbul:v4-pro": "simran_en_customer",
    },
    "hi-IN": {
        "bulbul:v4-flash": "aparna_hi_customer",
        "bulbul:v4-pro": "aparna_hi_customer",
    },
    "od-IN": {
        "bulbul:v4-flash": "ipsita_or_customer",
        # bulbul:v4-pro has no _or_ persona IDs on Sarvam API yet; None omits speaker so Sarvam uses its cross-lingual od-IN default instead of a Hindi persona.
        "bulbul:v4-pro": None,
    },
}
VOICES = {
    "en-IN": "simran_en_customer",
    "hi-IN": "aparna_hi_customer",
    "od-IN": "ipsita_or_customer",
}
DOCUMENT_LANGUAGES = {
    "auto": "indic",
    "indic": "indic",
    "en-IN": "en-IN",
    "hi-IN": "hi-IN",
    "od-IN": "od-IN",
}
_INDIC_SCRIPT_RE = re.compile(r"[\u0900-\u0DFF]")


def validate_voice_config(config: dict[str, dict[str, str | None]] = VOICE_CONFIG) -> None:
    for lang, mapping in config.items():
        if not isinstance(mapping, dict) or not mapping:
            raise ValueError(f"Missing model speaker mapping for {lang}")
        for model_id, speaker in mapping.items():
            if model_id not in MODELS:
                raise ValueError(f"Unexpected model {model_id} in VOICE_CONFIG[{lang}]")
            if lang == "od-IN" and isinstance(speaker, str) and "_hi_" in speaker:
                raise ValueError(f"Hindi persona {speaker!r} cannot be assigned to Odia.")


validate_voice_config()


def resolve_speaker(lang: str, model: str) -> str | None:
    if lang not in VOICE_CONFIG:
        raise ValueError(f"Unsupported language: {lang}")
    per_model = VOICE_CONFIG[lang]
    if model not in per_model:
        raise ValueError(f"Unsupported model {model} for {lang}")
    speaker = per_model[model]
    if lang == "od-IN" and isinstance(speaker, str) and "_hi_" in speaker:
        raise ValueError(f"Hindi persona {speaker!r} cannot be assigned to Odia.")
    return speaker
DAILY_LIMIT = _SETTINGS["daily_limit"]
PER_IP_DAILY_LIMIT = _SETTINGS["per_ip_daily_limit"]
GLOBAL_DAILY_LIMIT = _SETTINGS["global_daily_limit"]
FEEDBACK_HOURLY_LIMIT = _SETTINGS["feedback_hourly_limit"]
TRANSLATE_RETRY_PER_SCAN_LIMIT = _SETTINGS["translate_retry_per_scan_limit"]
TRANSLATE_RETRY_HOURLY_IP_LIMIT = _SETTINGS["translate_retry_hourly_ip_limit"]
MAX_SCANS = 50
# shortcut: in-memory 50-scan cache holds audio/annotations; rate limits, evaluation IDs & votes persist in SQLite
scans = {}
_scan_locks_guard = threading.Lock()
_scan_locks: weakref.WeakValueDictionary[str, threading.Lock] = weakref.WeakValueDictionary()


def _get_scan_lock(scan_id: str) -> threading.Lock:
    with _scan_locks_guard:
        lock = _scan_locks.get(scan_id)
        if lock is None:
            lock = threading.Lock()
            _scan_locks[scan_id] = lock
        return lock


def _current_state_version(scan_id: str) -> int | None:
    mem = scans.get(scan_id)
    if isinstance(mem, dict) and "state_version" in mem:
        return int(mem["state_version"])
    ev = get_evaluation(DB_PATH, scan_id)
    if ev is not None:
        return int(ev.get("state_version", 0))
    return None


def _client_ip(request: Request | None) -> str:
    if request is None:
        return "unknown"
    if os.getenv("TRUST_PROXY_HEADERS") == "1":
        fwd = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if fwd:
            return fwd[:64]
    return (request.client.host if request.client else "unknown")[:64]


def _require_admin(x_admin_token: str | None, authorization: str | None = None) -> None:
    candidate = x_admin_token
    if not candidate and authorization and authorization.lower().startswith("bearer "):
        candidate = authorization[7:].strip()
    if not ADMIN_TOKEN or not secrets.compare_digest(candidate or "", ADMIN_TOKEN):
        raise HTTPException(403, "Admin token required.")


def text_field(d):
    return {"type": "string", "description": d}


def num_field(d):
    return {"type": "number", "description": d}


SCHEMA = {
    "type": "object",
    "properties": {
        "bill_number": text_field("Bill or invoice number as printed"),
        "provider": text_field("Company that issued the bill"),
        "bill_date": text_field("Date the bill was issued, like 20 December 2026"),
        "due_date": text_field("Last date to pay, like 15 January 2027"),
        "billing_period": text_field("Billing cycle or month covered, like November 2026"),
        "billing_period_start": text_field("Start date of the billing period, if printed"),
        "billing_period_end": text_field("End date of the billing period, if printed"),
        "units_kwh": num_field("Electricity or service units consumed, if printed"),
        "previous_reading": num_field("Previous meter reading, if printed"),
        "current_reading": num_field("Current meter reading, if printed"),
        "previous_units_kwh": num_field("Previous-period consumption in units/kWh, if printed"),
        "unit_rate": num_field("Per-unit tariff rate in INR, if printed"),
        "energy_charges": num_field("Energy or consumption charges total in INR, if printed"),
        "fixed_charges": num_field("Fixed or demand charges total in INR, if printed"),
        "taxes": num_field("Total taxes and electricity duty in INR, if printed"),
        "late_fee": num_field("Late payment charge printed on the bill, in INR"),
        "discounts": num_field("Total discounts or rebates in INR, if printed"),
        "previous_balance": num_field("Previous arrears or balance brought forward in INR, if printed"),
        "payments_received": num_field("Payments received since last bill in INR, if printed"),
        "adjustments": num_field("Net adjustments or rounding in INR, if printed"),
        "total_amount": num_field("Total amount payable by the due date, in INR"),
        "charges": {
            "type": "array",
            "description": "Each charge line on the bill",
            "items": {
                "type": "object",
                "properties": {
                    "description": text_field("Charge name as printed"),
                    "amount": num_field(
                        "Amount in INR; negative for credits, rebates or discounts"
                    ),
                    "kind": text_field(
                        "One word: basic, usage, tax, extra, credit, subtotal, balance, payment, discount or adjustment. "
                        "extra means add-ons, penalties, arrears or other fees; "
                        "credit means rebates, discounts or negative adjustments"
                    ),
                },
            },
        },
    },
}


def extract(name, data, mime, document_language: str = "en-IN"):
    doc_lang = DOCUMENT_LANGUAGES.get(document_language)
    if not doc_lang:
        raise HTTPException(400, "Unsupported document language.")
    if not KEY or not KEY.strip():
        raise HTTPException(503, "AI service credentials are not configured.")
    try:
        job = client.doc_ai.extract(
            file=[(name, data, mime)], schema=json.dumps(SCHEMA), language=doc_lang
        )
        for _ in range(40):
            status = client.doc_ai.get_status(job_id=job.job_id).status
            if status in ("completed", "partially_completed"):
                return client.doc_ai.get_results(job_id=job.job_id)
            if status in ("failed", "rejected"):
                print("doc_ai_job_failed", status)
                raise HTTPException(502, "Could not read the bill. Try a clearer photo.")
            time.sleep(3)
    except HTTPException:
        raise
    except httpx.TimeoutException:
        print("doc_ai_timeout")
        raise HTTPException(504, "Bill extraction timed out. Please try again.")
    except Exception as exc:
        code = getattr(exc, "status_code", None)
        print("doc_ai_error", type(exc).__name__, code)
        if code in (401, 403):
            raise HTTPException(502, "Document AI authentication failed.")
        if code == 429:
            raise HTTPException(429, "Document AI rate limit reached. Please retry shortly.")
        raise HTTPException(502, "Could not read the bill. Try a clearer photo.")
    raise HTTPException(504, "Bill extraction timed out. Try a clearer photo.")


def _call_extract(name: str, data: bytes, mime: str, document_language: str):
    params = inspect.signature(extract).parameters
    if len(params) >= 4 or any(
        p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
        for p in params.values()
    ):
        return extract(name, data, mime, document_language)
    return extract(name, data, mime)


def request_id(r) -> str | None:
    try:
        body = r.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        body = {}
    err = body.get("error") if isinstance(body.get("error"), dict) else {}
    return (
        r.headers.get("x-request-id")
        or body.get("request_id")
        or err.get("request_id")
    )


def post(path, body):
    if not KEY or not KEY.strip():
        raise HTTPException(503, "AI service credentials are not configured.")
    try:
        r = httpx.post(
            f"https://api.sarvam.ai/{path}",
            json=body,
            headers={"api-subscription-key": KEY},
            timeout=90,
        )
    except httpx.TimeoutException:
        print(path, "timeout")
        raise HTTPException(504, "The AI service timed out. Please try again.")
    except httpx.RequestError as exc:
        print(path, "network_error", type(exc).__name__)
        raise HTTPException(502, "Could not reach the AI service. Please try again.")

    if r.status_code != 200:
        # Status and request ID only: error bodies can echo bill text or headers.
        print(path, r.status_code, request_id(r))
        if r.status_code in (401, 403):
            raise HTTPException(502, "AI service authentication failed.")
        if r.status_code == 429:
            raise HTTPException(429, "AI service is busy right now. Please try again shortly.")
        if r.status_code == 504:
            raise HTTPException(504, "The AI service timed out. Please try again.")
        if path == "translate":
            raise HTTPException(502, "Could not translate the bill explanation.")
        if path == "text-to-speech":
            raise HTTPException(502, "Audio generation temporarily unavailable.")
        raise HTTPException(502, "Sarvam could not create the summary.")

    try:
        payload = r.json()
    except ValueError:
        print(path, "invalid_json", request_id(r))
        raise HTTPException(502, "Received an invalid response from the AI service.")
    if not isinstance(payload, dict):
        raise HTTPException(502, "Received an invalid response from the AI service.")
    return payload


def segments(
    b: dict, math: dict | None = None, confidence: dict | None = None
) -> list[dict]:
    return build_summary_segments(b, math=math, confidence=confidence)


def summarise(b: dict, math: dict | None = None, confidence: dict | None = None) -> str:
    return " ".join(s["text"] for s in segments(b, math=math, confidence=confidence))[:900]


def chunks(text, limit=450):
    out, cur = [], ""
    for sentence in re.split(r"(?<=[.!?।])\s+", text.strip()):
        for piece in textwrap.wrap(sentence, limit):
            if cur and len(cur) + len(piece) + 1 > limit:
                out.append(cur)
                cur = piece
            else:
                cur = f"{cur} {piece}".strip()
    return out + [cur] if cur else out


def speak(text, lang, model):
    speaker = resolve_speaker(lang, model)
    parts = chunks(text)
    if not parts:
        raise AudioValidationError("Nothing to speak.")
    raw_chunks: list[str] = []
    for part in parts:
        payload = {
            "text": part,
            "language_code": lang,
            "model": model,
            "pace": 0.9,
        }
        if speaker is not None:
            payload["speaker"] = speaker
        r = post("text-to-speech", payload)
        if r.get("warnings"):
            print("text-to-speech warnings", model, r.get("request_id"))
        audios = r.get("audios") if isinstance(r, dict) else None
        if not isinstance(audios, list) or not audios or not isinstance(audios[0], str):
            raise AudioValidationError("Absent or malformed audio list in TTS response.")
        raw_chunks.append(audios[0])
    return combine_wav_chunks(raw_chunks)


def speak_model(text: str, lang: str, model: str) -> dict:
    try:
        audio = speak(text, lang, model)
        return {"model": model, "status": "success", "audio": audio}
    except Exception as exc:
        print("tts_model_failed", model, lang, type(exc).__name__)
        return {
            "model": model,
            "status": "failed",
            "audio": None,
            "error": "Audio generation temporarily unavailable",
        }


def generate_voice_outputs(
    text: str, lang: str, models: list[str] | None = None
) -> list[dict]:
    clips: list[dict] = []
    for model in models if models is not None else TTS_MODELS:
        clips.append(speak_model(text, lang, model))
    return clips


def get_scan(scan_id: str):
    scan = scans.get(scan_id)
    if not scan:
        raise HTTPException(404, "Scan the bill again.")
    return scan


def translate_text(text: str, target_lang: str, source_lang: str = "en-IN") -> str:
    res = post(
        "translate",
        {
            "input": text,
            "source_language_code": source_lang,
            "target_language_code": target_lang,
            "model": "mayura:v1",
            "mode": "formal",
        },
    )
    translated = res.get("translated_text") if isinstance(res, dict) else None
    if not isinstance(translated, str) or not translated.strip():
        raise HTTPException(502, "Could not translate the bill explanation.")
    return translated


def build_segments(
    bill: dict,
    output_lang: str,
    document_lang: str = "en-IN",
    math: dict | None = None,
    confidence: dict | None = None,
) -> list[dict]:
    segs = segments(bill, math=math, confidence=confidence)
    if not segs:
        return segs
    combined = "\n".join(s["text"] for s in segs)
    has_indic = bool(_INDIC_SCRIPT_RE.search(combined))
    if output_lang == "en-IN":
        if not has_indic:
            return segs
        src = document_lang if document_lang in ("hi-IN", "od-IN") else "auto"
        return [
            {
                "field": s["field"],
                "text": (
                    translate_text(s["text"], "en-IN", src)
                    if _INDIC_SCRIPT_RE.search(s["text"])
                    else s["text"]
                ),
            }
            for s in segs
        ]

    src = "auto" if (has_indic or document_lang not in ("en-IN",)) else "en-IN"
    batched = translate_text(combined, output_lang, src)
    parts = [p.strip() for p in batched.splitlines() if p.strip()]
    if len(parts) == len(segs):
        return [{"field": s["field"], "text": t} for s, t in zip(segs, parts)]
    return [
        {"field": s["field"], "text": translate_text(s["text"], output_lang, src)}
        for s in segs
    ]


def build_segments_resilient(
    bill: dict,
    output_lang: str,
    document_lang: str = "en-IN",
    math: dict | None = None,
    confidence: dict | None = None,
) -> tuple[list[dict], dict]:
    base_segs = segments(bill, math=math, confidence=confidence)
    if not base_segs:
        return base_segs, {
            "status": "not_required",
            "requested_language": output_lang,
            "effective_language": output_lang,
            "audio_language": output_lang,
            "audio_available": True,
            "fallback": False,
            "warning": None,
        }
    combined = "\n".join(s["text"] for s in base_segs)
    has_indic = bool(_INDIC_SCRIPT_RE.search(combined))
    if output_lang == "en-IN" and not has_indic:
        return base_segs, {
            "status": "not_required",
            "requested_language": "en-IN",
            "effective_language": "en-IN",
            "audio_language": "en-IN",
            "audio_available": True,
            "fallback": False,
            "warning": None,
        }

    try:
        translated_segs = build_segments(
            bill, output_lang, document_lang, math=math, confidence=confidence
        )
        return translated_segs, {
            "status": "translated",
            "requested_language": output_lang,
            "effective_language": output_lang,
            "audio_language": output_lang,
            "audio_available": True,
            "fallback": False,
            "warning": None,
        }
    except Exception as exc:
        # Log only safe metadata, never bill text or upstream error payloads.
        status_code = getattr(exc, "status_code", None)
        print("translation_fallback", output_lang, document_lang, type(exc).__name__, status_code)

        # Only label fallback as en-IN when text is genuinely free of Indic script fragments.
        if not has_indic:
            return base_segs, {
                "status": "fallback",
                "requested_language": output_lang,
                "effective_language": "en-IN",
                "audio_language": "en-IN",
                "audio_available": True,
                "fallback": True,
                "warning": (
                    f"Translation to {output_lang} is temporarily unavailable. "
                    "Showing an English (en-IN) fallback summary; audio uses the English voice configuration."
                ),
            }

        # Text contains English templates plus untranslated Indic script values: never claim pure en-IN or misroute TTS.
        return base_segs, {
            "status": "fallback_mixed",
            "requested_language": output_lang,
            "effective_language": "mixed",
            "audio_language": None,
            "audio_available": False,
            "fallback": True,
            "warning": (
                f"Translation to {output_lang} is temporarily unavailable. "
                "Showing a mixed source-script and English text fallback; speech playback and Voice Lab are paused until translation succeeds."
            ),
        }


@app.get("/")
def home():
    return FileResponse(STATIC_DIR / "landing.html")


@app.get("/app")
def scanner_app():
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/scan")
def scan(
    request: Request,
    file: UploadFile = File(...),
    lang: str | None = Form(None),
    output_language: str | None = Form(None),
    document_language: str = Form("en-IN"),
):
    out_lang = output_language or lang or "hi-IN"
    if out_lang not in VOICE_CONFIG:
        raise HTTPException(400, "Unsupported language.")
    if document_language not in DOCUMENT_LANGUAGES:
        raise HTTPException(400, "Unsupported document language.")

    try:
        data = file.file.read(MAX_UPLOAD_BYTES + 1)
    finally:
        try:
            file.file.close()
        except Exception:
            pass

    try:
        upload_meta = validate_upload_bytes(data)
    except UploadValidationError as exc:
        raise HTTPException(exc.status_code, str(exc))

    now_ist = datetime.datetime.now(IST)
    today = now_ist.date()
    ip = _client_ip(request)
    _ensure_storage_migrated()
    try:
        exceeded = consume_rate_limit(
            DB_PATH,
            today.isoformat(),
            [("global", GLOBAL_DAILY_LIMIT), (f"ip:{ip}", PER_IP_DAILY_LIMIT)],
        )
    except StorageError as exc:
        print("storage_error", type(exc).__name__)
        raise HTTPException(503, "Storage is temporarily unavailable. Please try again.")
    if exceeded:
        raise HTTPException(429, "Today's demo limit is reached.")

    res = _call_extract(
        upload_meta["safe_filename"],
        data,
        upload_meta["mime_type"],
        document_language,
    )
    annotations = res.annotations or {}
    bill = normalize_bill(res.result)
    raw_math = verify_bill(bill)
    conf_res = assess_confidence(bill, annotations)
    reconciliation = evaluate_reconciliation(bill, raw_math, conf_res)
    math_res = {
        **raw_math,
        "display_status": reconciliation["display_status"],
        "confidence_review": reconciliation["confidence_review"],
    }
    usage_res = interpret_usage(bill)
    segs, translation_info = build_segments_resilient(
        bill, out_lang, document_language, math=math_res, confidence=conf_res
    )
    effective_lang = translation_info["effective_language"]
    audio_lang = translation_info["audio_language"]
    audio_available = bool(translation_info["audio_available"])
    translation_ok = not translation_info["fallback"] and audio_available
    summary = " ".join(s["text"] for s in segs)[:900]

    try:
        valid_models = parse_tts_models(",".join(TTS_MODELS), MODELS)
    except ConfigError as exc:
        raise HTTPException(500, str(exc))
    pool = list(valid_models[:2])
    random.shuffle(pool)
    models = dict(zip(("A", "B"), pool))
    voices_map = {
        lbl: resolve_speaker(out_lang, m) or "model_default"
        for lbl, m in models.items()
    }
    scan_id = uuid.uuid4().hex
    try:
        initial_version = create_evaluation(
            DB_PATH,
            evaluation_id=scan_id,
            created_at=now_ist.isoformat(),
            output_lang=out_lang,
            doc_lang=document_language,
            models=models,
            voices=voices_map,
            translation_ok=translation_ok,
        )
    except StorageError as exc:
        print("storage_error", type(exc).__name__)
        raise HTTPException(503, "Storage is temporarily unavailable. Please try again.")

    while len(scans) >= MAX_SCANS:
        scans.pop(next(iter(scans)))
    scans[scan_id] = {
        "bill": bill,
        "notes": annotations,
        "confidence": conf_res,
        "reconciliation": reconciliation,
        "lang": out_lang,
        "effective_lang": effective_lang,
        "audio_lang": audio_lang,
        "audio_available": audio_available,
        "translation": translation_info,
        "document_language": document_language,
        "segments": segs,
        "summary": summary,
        "models": models,
        "state_version": initial_version,
        "audio": {},
    }
    return {
        "scan_id": scan_id,
        "bill": bill,
        "notes": annotations,
        "confidence": conf_res,
        "usage": usage_res,
        "segments": segs,
        "summary": summary,
        "output_language": out_lang,
        "effective_language": effective_lang,
        "audio_language": audio_lang,
        "audio_available": audio_available,
        "translation": translation_info,
        "document_language": document_language,
        "days_left": days_left(bill.get("due_date"), today),
        "math": math_res,
        "reconciliation": reconciliation,
        "state_version": initial_version,
        "voice_lab": len(models) > 1 and translation_ok,
    }


@app.delete("/api/scan/{scan_id}")
def delete_scan(scan_id: str):
    _ensure_storage_migrated()
    lock = _get_scan_lock(scan_id)
    with lock:
        try:
            in_db = delete_evaluation(DB_PATH, scan_id)
            in_log = scrub_jsonl_script(LOG, scan_id)
        except StorageError as exc:
            print("storage_error", type(exc).__name__)
            raise HTTPException(503, "Storage is temporarily unavailable. Please try again.")
        in_mem = scans.pop(scan_id, None) is not None
    if not in_mem and not in_db and not in_log:
        raise HTTPException(404, "Scan the bill again.")
    return {"deleted": True}


class CompareRequest(BaseModel):
    previous_id: str
    current_id: str


@app.post("/api/compare")
def compare(req: CompareRequest):
    if req.previous_id == req.current_id:
        raise HTTPException(400, "Pick two different scans.")
    previous, current = get_scan(req.previous_id), get_scan(req.current_id)
    return compare_bills(previous["bill"], current["bill"])


class SpeakRequest(BaseModel):
    scan_id: str
    label: Literal["A", "B"]
    segment: int | None = None


class VoicesRequest(BaseModel):
    scan_id: str


@app.post("/api/voices")
def speak_voices(req: VoicesRequest):
    scan = get_scan(req.scan_id)
    audio_available = bool(scan.get("audio_available", True))
    tts_lang = scan.get("audio_lang") if "audio_lang" in scan else (scan.get("effective_lang") or scan["lang"])
    is_fallback = bool((scan.get("translation") or {}).get("fallback"))
    if not audio_available or not tts_lang:
        voices = {
            label: {
                "status": "failed",
                "audio": None,
                "error": "Speech playback is unavailable for mixed-language fallback text. Retry translation first.",
                "language": None,
                "fallback": True,
            }
            for label in scan["models"]
        }
        return {
            "voices": voices,
            "language": None,
            "audio_available": False,
            "fallback": True,
        }
    text = " ".join(s["text"] for s in scan["segments"])[:900]
    voices = {}
    for label, model in scan["models"].items():
        if label in scan["audio"]:
            voices[label] = {
                "status": "success",
                "audio": scan["audio"][label],
                "language": tts_lang,
                "fallback": is_fallback,
            }
            continue
        res = speak_model(text, tts_lang, model)
        if res["status"] == "success":
            scan["audio"][label] = res["audio"]
            voices[label] = {
                "status": "success",
                "audio": res["audio"],
                "language": tts_lang,
                "fallback": is_fallback,
            }
        else:
            voices[label] = {
                "status": "failed",
                "audio": None,
                "error": res["error"],
                "language": tts_lang,
                "fallback": is_fallback,
            }
    return {
        "voices": voices,
        "language": tts_lang,
        "audio_available": True,
        "fallback": is_fallback,
    }


@app.post("/api/speak")
def speak_clip(req: SpeakRequest):
    scan = get_scan(req.scan_id)
    model = scan["models"].get(req.label)
    if not model:
        raise HTTPException(404, "Voice not available.")
    audio_available = bool(scan.get("audio_available", True))
    tts_lang = scan.get("audio_lang") if "audio_lang" in scan else (scan.get("effective_lang") or scan["lang"])
    if not audio_available or not tts_lang:
        raise HTTPException(
            409,
            "Speech playback is unavailable for mixed-language fallback text. Retry translation first.",
        )
    segs = scan["segments"]
    if req.segment is None:
        key = req.label
        text = " ".join(s["text"] for s in segs)[:900]
    else:
        if req.segment < 0 or req.segment >= len(segs):
            raise HTTPException(404, "Segment not found.")
        key = (req.label, req.segment)
        text = segs[req.segment]["text"]
    if key not in scan["audio"]:
        res = speak_model(text, tts_lang, model)
        if res["status"] != "success":
            raise HTTPException(502, res["error"])
        scan["audio"][key] = res["audio"]
    return {"audio": scan["audio"][key]}


class TranslateRetryRequest(BaseModel):
    scan_id: str


@app.post("/api/translate-retry")
def retry_translation(req: TranslateRetryRequest, request: Request):
    _ensure_storage_migrated()
    now_ist = datetime.datetime.now(IST)
    ip = _client_ip(request)
    hour_key = now_ist.strftime("%Y-%m-%dT%H")
    lock = _get_scan_lock(req.scan_id)
    with lock:
        scan = get_scan(req.scan_id)
        try:
            ev = get_evaluation(DB_PATH, req.scan_id)
        except StorageError as exc:
            print("storage_error", type(exc).__name__)
            raise HTTPException(503, "Storage is temporarily unavailable. Please try again.")
        if ev is None:
            raise HTTPException(404, "Scan the bill again.")
        if scan.get("voted") or int(ev.get("voted", 0)) != 0:
            raise HTTPException(409, "Cannot re-translate a bill after voting.")

        cur_ver = int(ev.get("state_version", scan.get("state_version", 0)))
        cur_trans = scan.get("translation") or {}
        already_translated = (
            not bool(cur_trans.get("fallback"))
            and (scan.get("effective_lang") or scan["lang"]) == scan["lang"]
            and int(ev.get("translation_ok", 1)) == 1
        )
        if already_translated:
            return {
                "reused": True,
                "segments": scan["segments"],
                "summary": scan["summary"],
                "output_language": scan["lang"],
                "effective_language": scan["lang"],
                "audio_language": scan.get("audio_lang") or scan["lang"],
                "audio_available": bool(scan.get("audio_available", True)),
                "translation": cur_trans,
                "state_version": cur_ver,
                "voice_lab": len(scan["models"]) > 1,
            }

        # Enforce persistent per-scan and per-IP retry budgets before calling Mayura.
        try:
            exceeded = consume_rate_limits(
                DB_PATH,
                [
                    ("scan_retry", f"scan:{req.scan_id}", TRANSLATE_RETRY_PER_SCAN_LIMIT),
                    (hour_key, f"retry_ip:{ip}", TRANSLATE_RETRY_HOURLY_IP_LIMIT),
                ],
            )
        except StorageError as exc:
            print("storage_error", type(exc).__name__)
            raise HTTPException(503, "Storage is temporarily unavailable. Please try again.")
        if exceeded:
            raise HTTPException(
                429, "Translation retry limit reached. Please wait or scan the bill again."
            )

        base_version = cur_ver
        bill_snapshot = {
            **scan["bill"],
            "charges": [dict(c) for c in (scan["bill"].get("charges") or [])],
        }
        out_lang = scan["lang"]
        doc_lang = scan.get("document_language", "en-IN")
        conf_snapshot = scan.get("confidence")
        edited_snapshot = set(scan.get("edited_fields") or ())
        rec_snapshot = scan.get("reconciliation")

    # Build candidate segments outside lock and outside any SQLite transaction.
    raw_math = verify_bill(bill_snapshot)
    rec = rec_snapshot or evaluate_reconciliation(
        bill_snapshot, raw_math, conf_snapshot, edited_snapshot
    )
    math_res = {
        **raw_math,
        "display_status": rec["display_status"],
        "confidence_review": rec["confidence_review"],
    }
    new_segs = build_segments(
        bill_snapshot, out_lang, doc_lang, math=math_res, confidence=conf_snapshot
    )
    new_summary = " ".join(s["text"] for s in new_segs)[:900]
    translation_info = {
        "status": "translated",
        "requested_language": out_lang,
        "effective_language": out_lang,
        "audio_language": out_lang,
        "audio_available": True,
        "fallback": False,
        "warning": None,
    }

    with lock:
        live_scan = scans.get(req.scan_id)
        if not live_scan:
            raise HTTPException(404, "Scan the bill again.")
        if live_scan.get("voted"):
            raise HTTPException(409, "Cannot re-translate a bill after voting.")
        try:
            new_ver = update_evaluation_state(
                DB_PATH,
                req.scan_id,
                translation_ok=True,
                expected_version=base_version,
            )
        except EvaluationNotFoundError as exc:
            raise HTTPException(404, str(exc))
        except (AlreadyVotedError, ConcurrentStateChangeError) as exc:
            raise HTTPException(409, str(exc))
        except StorageError as exc:
            print("storage_error", type(exc).__name__)
            raise HTTPException(503, "Storage is temporarily unavailable. Please try again.")

        live_scan["segments"] = new_segs
        live_scan["summary"] = new_summary
        live_scan["effective_lang"] = out_lang
        live_scan["audio_lang"] = out_lang
        live_scan["audio_available"] = True
        live_scan["translation"] = translation_info
        live_scan["state_version"] = new_ver
        live_scan["audio"].clear()
        models_count = len(live_scan["models"])

    return {
        "reused": False,
        "segments": new_segs,
        "summary": new_summary,
        "output_language": out_lang,
        "effective_language": out_lang,
        "audio_language": out_lang,
        "audio_available": True,
        "translation": translation_info,
        "state_version": new_ver,
        "voice_lab": models_count > 1,
    }


MAX_CORRECTIONS = 3


class Correction(BaseModel):
    scan_id: str
    field: Literal["total_amount", "due_date"]
    value: float | int | str


@app.post("/api/correct")
def correct(req: Correction):
    _ensure_storage_migrated()
    lock = _get_scan_lock(req.scan_id)
    with lock:
        scan = get_scan(req.scan_id)
        try:
            ev = get_evaluation(DB_PATH, req.scan_id)
        except StorageError as exc:
            print("storage_error", type(exc).__name__)
            raise HTTPException(503, "Storage is temporarily unavailable. Please try again.")
        if ev is None:
            raise HTTPException(404, "Scan the bill again.")
        if scan.get("voted") or int(ev.get("voted", 0)) != 0:
            raise HTTPException(409, "Cannot edit a bill after voting.")

        bill = scan["bill"]
        if req.field == "total_amount":
            dec = to_decimal(req.value)
            if dec is None or dec < 0 or dec > 100_000_000:
                raise HTTPException(400, "Enter a valid amount.")
            old_dec = to_decimal(bill.get("total_amount"))
            unchanged = old_dec is not None and old_dec == dec
            new_val = int(dec) if dec == dec.to_integral_value() else float(dec)
        else:
            if isinstance(req.value, bool) or not str(req.value).strip():
                raise HTTPException(400, "Enter a due date.")
            candidate_due = str(req.value).strip()[:80]
            if parse_unambiguous_date(candidate_due) is None:
                raise HTTPException(
                    400,
                    "Enter a clear due date with month name or ISO format (e.g. 15 January 2027 or 2027-01-15).",
                )
            new_val = candidate_due
            unchanged = bill.get("due_date") == new_val

        today = datetime.datetime.now(IST).date()
        if unchanged:
            raw_same = verify_bill(bill)
            rec_same = evaluate_reconciliation(
                bill, raw_same, scan.get("confidence"), set(scan.get("edited_fields") or ())
            )
            math_same = {
                **raw_same,
                "display_status": rec_same["display_status"],
                "confidence_review": rec_same["confidence_review"],
            }
            return {
                "bill": bill,
                "math": math_same,
                "reconciliation": rec_same,
                "days_left": days_left(bill.get("due_date"), today),
                "segments": scan["segments"],
                "summary": scan["summary"],
                "effective_language": scan.get("effective_lang") or scan["lang"],
                "audio_language": scan.get("audio_lang") if "audio_lang" in scan else (scan.get("effective_lang") or scan["lang"]),
                "audio_available": bool(scan.get("audio_available", True)),
                "translation": scan.get("translation"),
                "state_version": int(ev.get("state_version", scan.get("state_version", 0))),
                "voice_lab": len(scan["models"]) > 1
                and not bool((scan.get("translation") or {}).get("fallback")),
                "changed": False,
            }

        if scan.get("corrections", 0) >= MAX_CORRECTIONS:
            raise HTTPException(429, "Correction limit reached for this bill.")

        base_version = int(ev.get("state_version", scan.get("state_version", 0)))
        candidate_bill = {
            **bill,
            "charges": [dict(c) for c in (bill.get("charges") or [])],
            req.field: new_val,
        }
        candidate_edited = set(scan.get("edited_fields") or ()) | {req.field}
        prev_conf = scan.get("confidence") or {}
        candidate_conf = {
            **prev_conf,
            "fields": dict(prev_conf.get("fields") or {}),
            "charges": list(prev_conf.get("charges") or []),
            "attention": list(prev_conf.get("attention") or []),
        }
        out_lang = scan["lang"]
        doc_lang = scan.get("document_language", "en-IN")

    # Compute candidate and call Mayura WITHOUT holding per-scan lock or any SQLite transaction.
    if req.field in candidate_conf["fields"]:
        candidate_conf["fields"][req.field] = {
            "tier": "high",
            "score": 1.0,
            "has_source": candidate_conf["fields"][req.field].get("has_source", False),
        }
        candidate_conf["attention"] = [
            a for a in candidate_conf["attention"] if a.get("field") != req.field
        ]

    raw_math = verify_bill(candidate_bill)
    candidate_rec = evaluate_reconciliation(
        candidate_bill, raw_math, candidate_conf, candidate_edited
    )
    candidate_math = {
        **raw_math,
        "display_status": candidate_rec["display_status"],
        "confidence_review": candidate_rec["confidence_review"],
    }
    candidate_segs, translation_info = build_segments_resilient(
        candidate_bill,
        out_lang,
        doc_lang,
        math=candidate_math,
        confidence=candidate_conf,
    )
    candidate_summary = " ".join(s["text"] for s in candidate_segs)[:900]
    audio_lang = translation_info["audio_language"]
    audio_available = bool(translation_info["audio_available"])
    translation_ok = not translation_info["fallback"] and audio_available
    effective_lang = translation_info["effective_language"]

    # Re-acquire per-scan lock, conditionally transition SQLite row, then commit in memory.
    with lock:
        live_scan = scans.get(req.scan_id)
        if not live_scan:
            raise HTTPException(404, "Scan the bill again.")
        if live_scan.get("voted"):
            raise HTTPException(409, "Cannot edit a bill after voting.")
        if live_scan.get("corrections", 0) >= MAX_CORRECTIONS:
            raise HTTPException(429, "Correction limit reached for this bill.")
        try:
            new_ver = update_evaluation_state(
                DB_PATH,
                req.scan_id,
                translation_ok=translation_ok,
                expected_version=base_version,
            )
        except EvaluationNotFoundError as exc:
            raise HTTPException(404, str(exc))
        except (AlreadyVotedError, ConcurrentStateChangeError) as exc:
            raise HTTPException(409, str(exc))
        except StorageError as exc:
            print("storage_error", type(exc).__name__)
            raise HTTPException(503, "Storage is temporarily unavailable. Please try again.")

        live_scan["bill"] = candidate_bill
        live_scan["edited_fields"] = candidate_edited
        live_scan["confidence"] = candidate_conf
        live_scan["reconciliation"] = candidate_rec
        live_scan["segments"] = candidate_segs
        live_scan["summary"] = candidate_summary
        live_scan["effective_lang"] = effective_lang
        live_scan["audio_lang"] = audio_lang
        live_scan["audio_available"] = audio_available
        live_scan["translation"] = translation_info
        live_scan["state_version"] = new_ver
        live_scan["corrections"] = live_scan.get("corrections", 0) + 1
        live_scan["audio"].clear()
        models_count = len(live_scan["models"])

    return {
        "bill": candidate_bill,
        "math": candidate_math,
        "reconciliation": candidate_rec,
        "confidence": candidate_conf,
        "usage": interpret_usage(candidate_bill),
        "days_left": days_left(candidate_bill.get("due_date"), today),
        "segments": candidate_segs,
        "summary": candidate_summary,
        "effective_language": effective_lang,
        "audio_language": audio_lang,
        "audio_available": audio_available,
        "translation": translation_info,
        "state_version": new_ver,
        "voice_lab": models_count > 1 and translation_ok,
        "changed": True,
    }


class Caught(BaseModel):
    amount: bool = False
    date: bool = False
    names: bool = False
    clarity: bool = False


class CaughtPair(BaseModel):
    A: Caught
    B: Caught


Issue = Literal["numbers", "dates", "names", "pronunciation", "speed", "robotic", "other"]
RATING_KEYS = ("clarity", "pronunciation", "naturalness", "pacing")


class VoiceRating(BaseModel):
    clarity: int | None = Field(None, ge=1, le=5)
    pronunciation: int | None = Field(None, ge=1, le=5)
    naturalness: int | None = Field(None, ge=1, le=5)
    pacing: int | None = Field(None, ge=1, le=5)
    issue: Issue | None = None


class RatingPair(BaseModel):
    A: VoiceRating = Field(default_factory=VoiceRating)
    B: VoiceRating = Field(default_factory=VoiceRating)


class Feedback(BaseModel):
    scan_id: str
    winner: Literal["A", "B", "same"]
    caught: CaughtPair
    ratings: RatingPair = Field(default_factory=RatingPair)
    comment: str = ""
    share_script: bool = False
    state_version: int | None = None


@app.post("/api/feedback")
def feedback(v: Feedback, request: Request):
    _ensure_storage_migrated()
    now_ist = datetime.datetime.now(IST)
    ip = _client_ip(request)
    hour_key = now_ist.strftime("%Y-%m-%dT%H")
    try:
        exceeded = consume_rate_limit(
            DB_PATH,
            hour_key,
            [(f"fb_ip:{ip}", FEEDBACK_HOURLY_LIMIT)],
        )
    except StorageError as exc:
        print("storage_error", type(exc).__name__)
        raise HTTPException(503, "Storage is temporarily unavailable. Please try again.")
    if exceeded:
        raise HTTPException(429, "Too many feedback submissions. Please try again later.")

    try:
        entry_version = _current_state_version(v.scan_id)
    except StorageError as exc:
        print("storage_error", type(exc).__name__)
        raise HTTPException(503, "Storage is temporarily unavailable. Please try again.")
    if entry_version is None:
        raise HTTPException(404, "Scan the bill again.")
    expected_ver = v.state_version if v.state_version is not None else entry_version

    caught_dump = v.caught.model_dump()
    ratings_dump = v.ratings.model_dump()
    clean_comment = v.comment.strip()[:300]

    lock = _get_scan_lock(v.scan_id)
    with lock:
        active_scan = scans.get(v.scan_id)
        consented_script = (
            active_scan.get("summary")
            if (v.share_script and isinstance(active_scan, dict))
            else None
        )
        try:
            revealed_models = record_vote(
                DB_PATH,
                evaluation_id=v.scan_id,
                created_at=now_ist.isoformat(),
                winner=v.winner,
                caught=caught_dump,
                ratings=ratings_dump,
                comment=clean_comment,
                consented_script=consented_script,
                allowed_models=set(MODELS),
                allowed_languages=set(VOICE_CONFIG.keys()),
                expected_version=expected_ver,
            )
            ev = get_evaluation(DB_PATH, v.scan_id) or {}
        except EvaluationNotFoundError as exc:
            raise HTTPException(404, str(exc))
        except (DuplicateVoteError, ConcurrentStateChangeError) as exc:
            if isinstance(exc, DuplicateVoteError) and v.scan_id in scans:
                scans[v.scan_id]["voted"] = True
            raise HTTPException(409, str(exc))
        except KeyError:
            raise HTTPException(404, "Voice comparison is disabled.")
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        except StorageError as exc:
            print("storage_error", type(exc).__name__)
            raise HTTPException(503, "Storage is temporarily unavailable. Please try again.")

        if v.scan_id in scans:
            scans[v.scan_id]["voted"] = True
            scans[v.scan_id]["state_version"] = int(
                ev.get("state_version", entry_version + 1)
            )

        out_lang = ev.get("output_lang") or (active_scan or {}).get("lang") or "en-IN"
        entry = {
            "evaluation_id": v.scan_id,
            "lang": out_lang,
            "document_language": ev.get("doc_lang", "en-IN"),
            "voice": VOICES.get(out_lang),
            "voices": {"A": ev.get("voice_a"), "B": ev.get("voice_b")},
            "models": revealed_models,
            "winner": v.winner,
            "caught": caught_dump,
            "ratings": ratings_dump,
            "comment": clean_comment,
        }
        if consented_script:
            entry["script"] = consented_script
            entry["consent_policy_version"] = CONSENT_POLICY_VERSION
        try:
            with LOG.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass
    return {"evaluation_id": v.scan_id, "models": revealed_models}


def _all_vote_records() -> list[dict]:
    _ensure_storage_migrated()
    try:
        db_rows = list_votes(DB_PATH)
    except StorageError as exc:
        print("storage_error", type(exc).__name__)
        raise HTTPException(503, "Storage is temporarily unavailable. Please try again.")
    seen_ids = {r["evaluation_id"] for r in db_rows if r.get("evaluation_id")}
    if LOG.exists():
        for line in LOG.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                v = json.loads(line)
            except ValueError:
                continue
            ev_id = v.get("evaluation_id")
            if ev_id and ev_id in seen_ids:
                continue
            db_rows.append(v)
    return db_rows


@app.get("/api/results")
def results(
    x_admin_token: str | None = Header(None),
    authorization: str | None = Header(None),
):
    _require_admin(x_admin_token, authorization)
    totals = {}
    for v in _all_vote_records():
        if "models" in v:
            for label, model in v["models"].items():
                if model not in MODELS or v.get("lang") not in VOICE_CONFIG:
                    continue
                t = totals.setdefault(
                    f"{model} {v['lang']}",
                    {"votes": 0, "preferred": 0, "amount": 0, "date": 0, "names": 0, "clarity": 0},
                )
                t["votes"] += 1
                t["preferred"] += int(v.get("winner") == label)
                caught_lbl = (v.get("caught") or {}).get(label) or {}
                for k in ("amount", "date", "names", "clarity"):
                    t[k] += int(bool(caught_lbl.get(k)))
        elif "model" in v:
            if v["model"] not in MODELS or v.get("lang") not in VOICE_CONFIG:
                continue
            t = totals.setdefault(
                f"{v['model']} {v['lang']}",
                {"votes": 0, "preferred": 0, "amount": 0, "date": 0, "names": 0, "clarity": 0},
            )
            t["votes"] += 1
            for k in ("amount", "date", "names", "clarity"):
                t[k] += int(bool(v.get(k)))
    return totals


def safe_cell(value) -> str:
    text = "" if value is None else str(value)
    # Stop spreadsheets from running cells as formulas.
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@app.get("/api/report.csv")
def report(
    x_admin_token: str | None = Header(None),
    authorization: str | None = Header(None),
):
    _require_admin(x_admin_token, authorization)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(
        ["evaluation_id", "model", "voice", "language", "label", "preferred",
         "caught_amount", "caught_date", "caught_names", "caught_clarity",
         *RATING_KEYS, "issue", "comment"]
    )
    for v in _all_vote_records():
        if "models" not in v:
            continue
        for label, model in v["models"].items():
            if model not in MODELS or v.get("lang") not in VOICE_CONFIG:
                continue
            caught = v.get("caught", {}).get(label, {})
            rating = (v.get("ratings") or {}).get(label) or {}
            preferred = "same" if v.get("winner") == "same" else v.get("winner") == label
            voice_name = (
                (v.get("voices") or {}).get(label)
                or resolve_speaker(v["lang"], model)
                or "model_default"
            )
            w.writerow(
                [safe_cell(v.get("evaluation_id", "")),
                 safe_cell(model), safe_cell(voice_name),
                 safe_cell(v["lang"]), label, preferred,
                 caught.get("amount"), caught.get("date"),
                 caught.get("names"), caught.get("clarity", False),
                 *(rating.get(k) for k in RATING_KEYS), safe_cell(rating.get("issue")),
                 safe_cell(v.get("comment"))]
            )
    return Response(
        out.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="voice-report.csv"'},
    )
