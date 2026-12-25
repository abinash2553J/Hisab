# Hisab

Hisab reads an Indian utility or phone bill photo, shows the amount due and due date first on a tear-off stub, explains the bill aloud in **Odia (`od-IN`)**, **Hindi (`hi-IN`)**, or **English (`en-IN`)**, and optionally runs a blind voice comparison between two TTS models.

## Problem

Utility and telecom bills bury the payable total, due date, late fee, and extra charges (arrears, add-ons, surcharges) inside dense English tables. People who prefer Odia or Hindi—or anyone checking a bill on a small phone screen—often have to guess what they actually owe, when it is due, and which line items deserve a second look.

## How it works

1. **Client-side prep (`static/app.js`):** Normalizes phone camera EXIF rotation and scales large photos down to at most `2000px` before upload.
2. **Bill reading (`POST /api/scan`):** Extracts provider, printed due date, total amount, late fee, and line-item charges (with bounding boxes and confidence scores) via Sarvam Document Intelligence, computes an India-time (`UTC+5:30`) day countdown for unambiguous printed dates (`10 January 2027`, `20 Dec 2026`), builds a short plain-language summary calling out `extra` charges, and translates non-English summaries with `mayura:v1`.
3. **Numbers before audio:** The tear-off bill stub and charge list render immediately (`Worth checking` on extra fees, `Check on bill` when OCR confidence `< 0.7`). Tapping a charge highlights its source box on the original bill—sticky beside the list on wide screens (`>= 800px`) or in a bottom-sheet `<dialog>` on phones.
4. **On-demand speech (`POST /api/speak`):** Requests Voice `A` asynchronously after the bill is on screen and caches the WAV clip in memory. If TTS fails, the bill stays visible with a **Try the audio again** button.
5. **Blind Voice Lab (`POST /api/feedback` & `GET /api/results`):** When two models are configured, tapping **Voice Lab** fetches Voice `B` on demand in a shuffled `A`/`B` order. Model names never reach the browser until the vote is saved. Spoken bill text is logged only when the user explicitly ticks the consent box, and is never returned by `/api/results`.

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
```

Start the server with a **single worker**:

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
