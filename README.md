# Hisab

Hisab reads an Indian utility or phone bill photo, shows the amount due and due date first on a tear-off stub, explains the bill aloud in **Odia (`od-IN`)**, **Hindi (`hi-IN`)**, or **English (`en-IN`)**, and optionally runs a blind voice comparison between two TTS models.

## Problem

Utility and telecom bills bury the payable total, due date, late fee, and extra charges (arrears, add-ons, surcharges) inside dense English tables. People who prefer Odia or Hindi—or anyone checking a bill on a small phone screen—often have to guess what they actually owe, when it is due, and which line items deserve a second look.

## How it works

1. **Client-side prep (`static/app.js`):** Normalizes phone camera EXIF rotation and scales large photos down to at most `2000px` before upload.
2. **Bill reading (`POST /api/scan`):** Extracts provider, bill date, billing period, units (kWh), printed due date, total, late fee, and line-item charges (credits as negative amounts) with bounding boxes and confidence scores via Sarvam Document Intelligence. Computes an India-time (`UTC+5:30`) day countdown for unambiguous printed dates (`10 January 2027`, `20 Dec 2026`) and translates the explanation with `mayura:v1`.
3. **Numbers before audio:** The tear-off stub (amount, due date, countdown, late fee, period, units) and charge list render immediately. Badges use words, not colour alone: `Worth checking` on extra fees, `Check on bill` below `0.7` confidence, `Not found` for missing values (never `₹0`).
4. **Math check:** Python adds the charge lines with `Decimal` and compares them to the total (₹1 rounding allowed). A mismatch shows “These lines don’t add up to the total”; any missing amount gives `unknown` and no warning.
5. **Evidence Lens and corrections (`POST /api/correct`):** Tapping a charge highlights it on the bill (sticky on wide screens, bottom sheet on phones) with a zoom toggle. The amount and due date can be corrected (`Edited by you`), up to 3 changes per scan; unchanged values are ignored. Corrections are refused after a vote so the voted script stays fixed.
6. **Listen Along (`POST /api/speak`):** The explanation is split into per-field segments, each spoken and cached separately. The matching field on screen is highlighted while its clip plays. Playback stops on a new upload or correction. A fixed glossary explains fixed charge, energy charge, late fee and billing period in all three languages.
7. **Blind Voice Lab (`POST /api/feedback`, `GET /api/results`):** With two models configured, Voice `B` is fetched only when the lab is opened. Model names reach the browser only after the vote is saved, and one vote is allowed per scan. Optional 1–5 ratings (clarity, pronunciation, naturalness, pacing) and an issue category are recorded. Spoken text is logged only with explicit consent and is never returned by `/api/results`.
8. **Voice report (`GET /api/report.csv`):** Admin-only CSV (requires the `X-Admin-Token` header matching `ADMIN_TOKEN`) with model, voice, language and ratings. Comment cells starting with `=`, `+`, `-` or `@` are prefixed with an apostrophe.
9. **Share card and reminder:** A canvas card with only the amount, due date and units (no provider, name or bill photo), previewed before download, plus an `.ics` calendar file when the due date parses.
10. **Bill comparison (`POST /api/compare`):** Compares the current scan with your previous one: changes in total, units and each charge (matched by trimmed, lower-cased name; unmatched lines shown as new or gone). No percentage is shown when the earlier value is zero or missing, and a warning appears when providers differ.
11. **Privacy:** The page says the photo is sent to Sarvam before upload. **Delete this scan** (`DELETE /api/scan/{scan_id}`) removes the app’s copy and its audio, not Sarvam’s. Server logs keep only status codes and request IDs, never bill text or error bodies.

## Screenshots

> Add phone and tilted-bill captures here after running the live device checks (keep real personal bills out of the repo; use the fictional sample bill only):
>
> - `docs/bill-stub.png` — Tear-off stub (`Amount due`, `Due date`, countdown pill) and `Worth checking` row highlight at mobile width.
> - `docs/voice-lab.png` — Blind `Voice A` / `Voice B` comparison and post-vote model reveal.

## Run locally

Requires Python 3.11+.

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\pip install -r requirements-dev.txt
```

Create `.env` in the project root:

```ini
SARVAM_API_KEY=your_key_here
# Public deployment: keep Flash-only until Sarvam approves sharing Pro audio
TTS_MODELS=bulbul:v4-flash
# Local blind A/B testing:
# TTS_MODELS=bulbul:v4-flash,bulbul:v4-pro
# Enables GET /api/report.csv (leave unset to disable it)
ADMIN_TOKEN=choose_a_long_random_string
```

Start the server with a **single worker** (`/` serves the landing page; `/app` opens the bill scanner):

```powershell
.\.venv\Scripts\uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1
```

Run the zero-credit test suite (stubs all Sarvam calls):

```powershell
.\.venv\Scripts\python -m pytest -q
```

## What the voice test showed

Treat `/api/results` as **informal feedback**, not a controlled benchmark. Each row in `/api/results` aggregates per `<model> <lang>`:

- `votes` — total blind comparisons including that model
- `preferred` — times listeners picked that voice as clearer (`winner` of `A` vs `B`; `"same"` increments neither)
- `amount`, `date`, `names` — how often listeners clearly caught the payable total, due date, and charge names

> **Field notes placeholder (fill in after the ≥3-person phone test & tilted-bill check):**
> - **Phone scan observations (≥3 testers):** _[Note where people hesitated on upload, play button, charge tap, or Voice Lab.]_
> - **Tilted printed sample bill:** _[Note extraction accuracy and bounding-box alignment on an angled camera shot.]_
> - **Blind listening takeaway (`od-IN` / `hi-IN` / `en-IN`):** _[Summarize clarity differences on rupee figures, dates, and provider/charge names from `/api/results`.]_

## Limits

- **Informal feedback, not sybil-proof:** Repeat votes are blocked per `scan_id` (`409`), but uploading the same bill photo again creates a new scan and allows another vote.
- **Single-worker, in-memory state:** Active scans (last 50) and the daily 15-scan counter live in process memory. Run with `--workers 1`; restarting the server clears active `scan_id`s (prompting `"Scan the bill again."`) and resets the daily counter, so `DAILY_LIMIT` is a soft demo guard rather than a hard credit cap.
- **Ambiguous dates omit countdowns:** Numeric dates like `03/04/2027` (`DD/MM` vs `MM/DD`) show the printed string as-is without guessing a day countdown.
- **Photo quality & missing fields:** Heavily blurred, angled, or cropped photos may miss fields; missing totals or dates display `Not found` (never `₹0`), and low-confidence amounts (`< 0.7`) are tagged `Check on bill`.
- **Single-model public mode:** When `TTS_MODELS` lists one model (`bulbul:v4-flash`), Voice Lab is automatically hidden and `B` requests return `404`.
- **Comparison needs both scans in memory:** It compares against your previous scan in the same browser session; after a restart or deletion you must scan the earlier bill again.
- **Glossary not yet reviewed:** The Odia and Hindi glossary text still needs checking by a native speaker of each language.
- **Reminder date uses the countdown:** The `.ics` date is India-time today plus the server's day count, so it is offered only when the printed due date parses.
