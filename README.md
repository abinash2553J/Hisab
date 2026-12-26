# Hisab (हिसाब · ହିସାବ)

Hisab is a multilingual bill understanding, arithmetic verification, and voice explanation system built for Indian households on Sarvam AI. Upload a utility or telecom bill photo to see what is owed, verify whether the printed numbers add up, inspect where every figure came from on the original bill, and hear the explanation aloud in **Odia (`od-IN`)**, **Hindi (`hi-IN`)**, or **English (`en-IN`)** with blind comparison across **Bulbul V4 Flash** and **Bulbul V4 Pro**.

## 1. Problem Statement

Indian electricity and utility bills pack payable totals, due dates, slab charges, electricity duties, arrears, rebates, and late-payment penalties into dense tables. Households whose first language is Odia or Hindi—or anyone checking a bill on a small mobile screen—often struggle to tell:

1. How much to pay and by what date.
2. Whether extra fees, previous arrears, or arithmetic discrepancies are hidden in the table.
3. What unfamiliar English terms like *Fixed charge* or *Electricity duty* actually mean.

Hisab does not merely read a bill aloud: it extracts structured fields with bounding-box provenance, reconciles the arithmetic deterministically in Python `Decimal`, and speaks an honest, evidence-backed summary.

## 2. Architecture

| Layer | Module / Technology | Responsibility |
|---|---|---|
| API & Orchestration | `main.py` (FastAPI) | HTTP routes, language routing, independent TTS orchestration, secret-safe error handling |
| Document Extraction | `services/bill_extractor.py` + Sarvam Document AI | 21-field schema normalization, 4-tier confidence scoring, usage & meter-reading interpretation, 9-part summary segments |
| Arithmetic Verification | `services/bill_calculator.py` + `billing.py` | Deterministic `Decimal` bill calculator (`MATCH`, `MISMATCH`, `INSUFFICIENT_DATA`) with pre-tax vs tax-inclusive subtotal disambiguation |
| Upload Security | `services/upload_validator.py` (Pillow `13.0.0`) | Mandatory full image decoding (`verify()` + `load()`), magic-byte sniffing (JPEG/PNG/WebP), decompression-bomb rejection, 5 MB / 8192px / 25 MP limits |
| Audio Validation | `services/audio_utils.py` | Base64 + PCM WAV header/frame validation and sample-rate / channel / width normalization across chunks |
| Persistence & Settings | `services/storage.py` + `services/config.py` (SQLite WAL) | `.env`-first validated settings, atomic `BEGIN IMMEDIATE` rate limits, evaluation locks, consent-only script storage, and deterministic deletion |
| Frontend | `static/index.html`, `static/app.js`, `static/styles.css`, `static/landing.html`, `static/share.js` | Oura × Indian Bahi-Khata UI, Evidence Lens (220% zoom), Listen Along, blind Voice Lab, share slip & `.ics` reminder |

## 3. Features

- **Decoupled Document & Output Languages:** Extract bills printed in English (`en-IN`), Odia (`od-IN`), Hindi (`hi-IN`), or mixed Indic (`auto` → `indic`) and generate explanations independently in `od-IN`, `hi-IN`, or `en-IN`.
- **Confidence-Aware Deterministic Reconciliation:** Categorizes only explicitly allowlisted charge `kind` values (`basic`, `usage`, `tax`, `extra`, `credit`, `subtotal`, `subtotal_pre_tax`, `subtotal_tax_inclusive`, `grand_total`, `balance`, `payment`, `discount`, `rebate`, `adjustment`) and usable descriptions in Python `Decimal`. Unlabelled or unsupported-kind rows and ambiguous subtotal/tax combinations return `INSUFFICIENT_DATA` rather than defaulting to `additive`. Green **Arithmetic reconciles** (`ARITHMETIC_MATCH`) requires high OCR confidence (`>= 0.85`) on `total_amount` and on both the amount and classification/description signal of every participating row; otherwise the UI renders **Source values need review** (`REVIEW_REQUIRED`).
- **Truthful Translation Fallback, Bounded Retry & Race-Safe Transitions:** If Sarvam Mayura fails on pure-ASCII English source segments, `/api/scan` returns an `en-IN` audio fallback with Voice Lab paused. If extracted fields contain Indic script fragments, `/api/scan` returns `effective_language: "mixed"`, `audio_language: null`, and `audio_available: false` so mixed-script text is never mislabeled as pure English or sent to incompatible TTS voices. `POST /api/translate-retry` is idempotent once translated and bounded by SQLite per-scan and per-IP quotas. Corrections, retries, votes, and deletions serialize per scan and verify SQLite `state_version` + `rowcount == 1` atomically.
- **Consent-First Privacy & Versioned Legacy Migration:** Spoken explanation scripts are never persisted before voting and are saved locally with feedback (`consent_policy_version = 2`) only when the user opts in. Startup/access runs versioned migration `purge_legacy_unconsented_scripts_v1` (`schema_migrations` v1, failing closed if storage cannot be cleaned) to purge any pre-v2 `evaluations.summary`, `feedback_votes.script`, and `results.jsonl` `script` fields. `DELETE /api/scan/{scan_id}` removes active memory and scrubs all local script copies (preserving only non-identifying aggregate vote fields: `evaluation_id`, `output_lang`, `doc_lang`, `models`, `voices`, `winner`, `caught`, `ratings`, and optional `comment` if already voted). Local deletion cannot remove data already processed or retained by Sarvam AI on provider servers.
- **Four-Tier Confidence & Click-to-Locate Evidence Lens:** Flags `High confidence` (`0.85–1.00`), `Review recommended` (`0.60–0.84`), `Low confidence` (`< 0.60`), and `Unknown` (missing, shown as `Not found`, never `₹0`). Tapping any charge or overview value frames its bounding box on the original bill image.
- **Distinct Visual Indicators:** Separates **Yellow** (additional charges), **Amber dashed warning** (low/review extraction confidence), **Green** (reconciliation matched), and **Red** (calculation discrepancy), paired with plain-language labels and an on-screen legend.
- **Independent Dual-Model Speech & Blind Voice Lab:** Preserves both `bulbul:v4-flash` and `bulbul:v4-pro` with isolated error handling so one model failing never blocks the other or the text summary. Model names remain hidden on the server until a listener submits their vote.
- **Inline Corrections, Two-Bill Comparison & Privacy-Safe Sharing:** Edit `total_amount` or `due_date` (up to 3 edits before voting), compare consecutive scans, export a PII-free canvas card or `.ics` due-date reminder, or delete the scan immediately.

## 4. Sarvam Integrations

1. **Sarvam Document Intelligence (`client.doc_ai.extract`):** Structured JSON schema extraction with per-field confidence scores and normalized bounding boxes, parameterized by `document_language` (`en-IN`, `od-IN`, `hi-IN`, or `indic`).
2. **Sarvam Mayura (`mayura:v1`, `POST /translate`):** Formal segment translation between `document_language` and `output_language` (skipped when an English bill is requested in English; invoked in reverse when an Odia/Hindi bill is requested in English).
3. **Sarvam Bulbul V4 TTS (`POST /text-to-speech`):**
   - Retains both `bulbul:v4-flash` and `bulbul:v4-pro`.
   - Model-aware `VOICE_CONFIG`:
     - `en-IN`: `simran_en_customer` (Flash & Pro)
     - `hi-IN`: `aparna_hi_customer` (Flash & Pro)
     - `od-IN`: `ipsita_or_customer` on `bulbul:v4-flash`; omitted `speaker` (`None`, using Sarvam's cross-lingual `od-IN` model default) on `bulbul:v4-pro` because `bulbul:v4-pro` currently exposes no `_or_` speaker IDs. Validated at startup so a Hindi (`_hi_`) persona can never be assigned to Odia.

## 5. Installation

Requires **Python 3.11+**.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\pip install -r requirements-dev.txt
```

Copy `.env.example` to `.env` and fill in your credentials:

```powershell
Copy-Item .env.example .env
```

## 6. Environment Variables

Process environment variables take precedence over `.env`; `.env` is loaded before any setting (including `HISAB_DB_PATH`) is resolved. Invalid numeric limits or unknown/duplicate `TTS_MODELS` fail fast at startup with `ConfigError`.

| Variable | Default | Description |
|---|---|---|
| `SARVAM_API_KEY` | *(required)* | Sarvam AI API subscription key (kept strictly on backend) |
| `TTS_MODELS` | `bulbul:v4-flash,bulbul:v4-pro` | Comma-separated Bulbul models for Listen Along & Voice Lab |
| `ADMIN_TOKEN` | *(empty — disables admin routes)* | Secret token required via `X-Admin-Token` or `Authorization: Bearer` for `/api/results` and `/api/report.csv` |
| `HISAB_DB_PATH` | `hisab.db` | SQLite database path for rate limits, evaluation sessions, and votes |
| `DAILY_LIMIT` | `15` | Default per-IP daily scan cap when `PER_IP_DAILY_LIMIT` is unset |
| `PER_IP_DAILY_LIMIT` | `DAILY_LIMIT` (`15`) | Independently enforced per-IP daily scan limit (explicit values always win) |
| `GLOBAL_DAILY_LIMIT` | `50` | Independently enforced hard global daily scan cap across all users (explicit values always win) |
| `FEEDBACK_HOURLY_LIMIT` | `20` | Per-IP hourly feedback submission limit |
| `TRANSLATE_RETRY_PER_SCAN_LIMIT` | `3` | Maximum Mayura retry attempts per fallback scan (persisted in SQLite) |
| `TRANSLATE_RETRY_HOURLY_IP_LIMIT` | `15` | Maximum Mayura retry attempts per IP per hour (persisted in SQLite) |
| `TRUST_PROXY_HEADERS` | `0` | Set to `1` only behind a trusted reverse proxy setting `X-Forwarded-For` |

## 7. API Endpoints

| Method & Path | Auth | Purpose |
|---|---|---|
| `GET /` | Public | Hisab product landing page & interactive trilingual preview |
| `GET /app` | Public | Main Hisab bill scanner application |
| `POST /api/scan` | Public (rate-limited) | Multipart upload (`file`, `output_language` / `lang`, `document_language`). Returns `scan_id`, `state_version`, `bill`, `confidence`, `reconciliation`, `usage`, `math`, `segments`, `summary`, `effective_language`, `audio_language`, `audio_available`, `translation`, `days_left`, `voice_lab`. |
| `POST /api/translate-retry` | Public (rate-limited) | Idempotent on already-translated scans (`reused: true`); otherwise retries Mayura within per-scan and per-IP SQLite budgets and atomically updates `state_version`, language labels, `audio_available`, and `voice_lab`. |
| `POST /api/speak` | Public | Synthesizes cached full or per-segment audio for blinded label `A` or `B` (`409` if `audio_available` is `false`). |
| `POST /api/voices` | Public | Independently synthesizes blinded `A` and `B` clips (`status: "success" \| "failed"`) so one model failing never blocks the other. |
| `POST /api/correct` | Public | Race-safe update of `total_amount` or unambiguous `due_date` (max 3 edits, locked after voting via `state_version` + `voted = 0` rowcount check). |
| `POST /api/compare` | Public | Compares two active `scan_id`s across total, units, and line items. |
| `DELETE /api/scan/{scan_id}` | Public | Removes unvoted evaluation data or atomically scrubs retained `script` text across SQLite and `results.jsonl` alongside active memory. |
| `POST /api/feedback` | Public (rate-limited) | Race-safe single vote per `scan_id` (`state_version` checked; local `script` retained only on explicit opt-in under `consent_policy_version = 2`) and reveals `models`. |
| `GET /api/results` | Admin (`X-Admin-Token`) | Aggregated per-model, per-language comprehension and preference counts (never includes bill scripts). |
| `GET /api/report.csv` | Admin (`X-Admin-Token`) | Formula-escaped CSV export of voice evaluations. |

## 8. Local Development & Testing

Start the local FastAPI server:

```powershell
.\.venv\Scripts\uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

Open `http://127.0.0.1:8000` (landing page) or `http://127.0.0.1:8000/app` (scanner).

Run the zero-credit automated test suite (all Sarvam API calls mocked):

```powershell
.\.venv\Scripts\python -m pytest -q
```

Test modules:
- `tests/test_scan.py` — Multilingual (`en-IN`, `hi-IN`, `od-IN`) scan flows and cross-language `document_language` ↔ `output_language` matrix
- `tests/test_calculator.py` — Deterministic `Decimal` reconciliation (`MATCH`, `MISMATCH`, `INSUFFICIENT_DATA`, subtotals, discounts, payments, negative adjustments)
- `tests/test_extractor.py` — 21-field schema normalization, 4-tier confidence scoring, usage/meter interpretation, and 9-part summary engine
- `tests/test_speech.py` — Independent `bulbul:v4-flash` and `bulbul:v4-pro` execution, partial/total failure isolation, and Odia speaker validation
- `tests/test_validation.py` — Empty/oversized/malformed upload rejection, magic-byte sanitization, WAV validation/normalization, and secret-safe error handling
- `tests/test_feedback.py` — SQLite rate-limit persistence across restarts, duplicate-vote prevention, forged-ID rejection, and admin endpoint protection

## 9. Deployment

1. Provision a Python 3.11+ host with persistent disk mounted for `HISAB_DB_PATH` (or point `HISAB_DB_PATH` to a mounted volume).
2. Set `SARVAM_API_KEY`, a strong random `ADMIN_TOKEN`, `GLOBAL_DAILY_LIMIT`, and `PER_IP_DAILY_LIMIT` in environment variables.
3. Run behind HTTPS (e.g., Caddy/Nginx); set `TRUST_PROXY_HEADERS=1` only if the proxy strips client-spoofed `X-Forwarded-For` headers.
4. Note: Active scan images/annotations/audio clips live in bounded process memory (`MAX_SCANS = 50`), while rate limits, evaluation sessions, and votes persist in SQLite. Run `--workers 1` unless scan blobs are moved to shared external cache.

## 10. Limitations

- **Active audio/annotation cache is per-process:** While rate limits and voice votes survive restarts in SQLite, active `scan_id` audio/bbox state clears on process restart (`404 Scan the bill again.`).
- **`bulbul:v4-pro` Odia persona availability (methodological note):** Sarvam currently exposes dedicated `_or_` personas (`ipsita_or_customer`, etc.) on `bulbul:v4-flash`, while `bulbul:v4-pro` uses its cross-lingual `od-IN` model default. Odia Voice Lab evaluations therefore compare model-plus-voice configurations rather than model weights alone.
- **Ambiguous numeric dates:** Slash dates like `03/04/2027` are displayed verbatim without guessing `DD/MM` vs `MM/DD` for the day countdown.
- **Listener feedback is observational:** Small vote totals reflect informal comprehension checks on individual bills and must not be treated as a statistically powered benchmark.

## 11. Demo Instructions

1. Start the server and open `http://127.0.0.1:8000/app`.
2. Choose **Bill language** (`English bill` or `Odia bill`) and **Explanation language** (`ଓଡ଼ିଆ (Odia)`, `हिन्दी (Hindi)`, or `English`).
3. Click **Scan a bill** and upload a clear photo of an electricity or utility bill.
4. Review the **Bahi stub** (amount due, due date countdown, billing period, units, meter readings) and the **Mathematical verification** card (`Reconciliation matched` in green or `Calculation discrepancy` in red).
5. Tap any figure or charge row to highlight its source region in the **Evidence Lens** (use **Zoom in** for 220% inspection).
6. Press **Play explanation** to listen sentence-by-sentence while matching fields highlight on screen.
7. Expand **Voice Lab** to compare blinded **Voice A** and **Voice B** (`bulbul:v4-flash` vs `bulbul:v4-pro`), tick comprehension items (amount, due date, charge names, overall clarity), and save your vote to reveal which model produced each voice.
