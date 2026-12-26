# Hisab redesign: implementation plan

## Design

**Goal:** someone sees the amount and due date first, hears the bill explained, then helps compare two voices without knowing which model is which.

**Approach:** restyle the current app with plain HTML, CSS and JavaScript on FastAPI. A React rebuild was rejected because it adds a build step for little visible gain.

**Screen order:** upload button, bill stub (amount and due date), play button, charges with the original bill, Voice Lab.

**Look:** paper `#F6F1E7`, ink `#1F2328`, orange `#A84612`. The Anek font family covers Latin, Odia and Devanagari. The one bold element is a tear-off stub with a perforated edge holding the amount.

## Rules for every task

- Languages are `od-IN`, `hi-IN` and `en-IN`.
- The browser never receives a model name before a vote is saved.
- With one model in `TTS_MODELS`, Voice Lab is hidden. The public link stays Flash only until Sarvam approves sharing Pro audio.
- Always show the due date as printed.
- Keys, real bills, `results.jsonl` and the preview docs link stay out of the repo.
- Text from a bill goes into the page with `textContent` only.
- Tests replace all Sarvam calls, so they cost no credits.

## Failure cases to test

| Case | Expected behaviour | Task |
| --- | --- | --- |
| Due date such as `03/04/2027` | No day countdown | 1 |
| Total or due date missing | Shows Not found, never zero or a blank | 3 |
| Voice generation fails | Bill stays visible with a retry button | 4 |
| Server restarted after a scan | Asks the person to scan again | 2 |
| Second upload while the first is loading | Old response is ignored | 3 |

## Files

| File | Job |
| --- | --- |
| `main.py` | Routes, Sarvam calls, scan memory |
| `billing.py` | Due date countdown |
| `static/index.html` | Page structure |
| `static/styles.css` | Look and layout |
| `static/app.js` | Upload, results, audio, voting |
| `tests/test_app.py` | Backend tests |

## Task 1: Due date countdown

**Files:** create `billing.py`, `tests/test_app.py`.

**Produces:** `days_left(due: str | None, today: date) -> int | None`. Accept only `%d %B %Y` and `%d %b %Y`.

- [ ] Write the failing test:

```python
def test_days_left():
    today = date(2026, 12, 25)
    assert days_left("10 January 2027", today) == 16
    assert days_left("20 Dec 2026", today) == -5
    assert days_left("03/04/2027", today) is None
    assert days_left(None, today) is None
```

- [ ] Run `pytest -q` and see it fail.
- [ ] Write the function, then see the test pass.
- [ ] Commit: `add due date countdown`.

## Task 2: Split reading from speaking

**Files:** modify `main.py`, `tests/test_app.py`; create `requirements-dev.txt` with `pytest`.

**Consumes:** `days_left`, and the existing `extract`, `summarise`, `post` and `speak(text, lang, model) -> str`.

**Produces:**

| Route | Takes | Returns |
| --- | --- | --- |
| `POST /api/scan` | `file`, `lang` | `scan_id`, `bill`, `notes`, `summary`, `days_left`, `voice_lab` |
| `POST /api/speak` | `scan_id`, `label` (`A` or `B`) | `audio` |
| `POST /api/feedback` | `scan_id`, `winner` (`A`, `B`, `same`), `caught`, `comment`, `share_script` | `models` for A and B |
| `GET /api/results` | nothing | per model and language: `votes`, `preferred`, `amount`, `date`, `names` |

- Keep the last 50 scans in a dictionary, with `lang`, `summary` and a shuffled model order. Audio is made only when asked for, then cached.
- `caught` holds `amount`, `date` and `names` booleans for A and for B. Limit `comment` to 300 characters.
- Save the spoken text only when `share_script` is true, and never return it from `/api/results`.
- Use the India date (UTC+5:30) for the countdown.

* [ ] Write failing tests `test_scan_hides_models` (no `bulbul` anywhere in the response), `test_unknown_scan_is_404` (detail `Scan the bill again.`), `test_single_model_disables_lab` (`voice_lab` is false and label `B` returns 404) and `test_script_saved_only_with_consent`.
* [ ] Run `pytest -q` and see them fail.
* [ ] Implement the routes and mount `static/` at `/static`.
* [ ] Run `pytest -q` and see all tests pass.
* [ ] Commit: `split scan, speech and feedback`.

## Task 3: Bill screen

**Files:** rewrite `static/index.html`; create `static/styles.css`, `static/app.js`.

**Consumes:** `/api/scan`.

**Produces:** `renderBill(data)`, `showSource(note, rowElement)`, and a `current` object holding `scanId` and `requestNo`.

- [ ] Build the upload button, the language picker and the bill stub.
- [ ] Show the countdown as `Due in N days`, `Due today` or `Was due N days ago`. Hide it when `days_left` is null.
- [ ] List the charges, with `extra` ones marked `Worth checking` in words as well as colour.
- [ ] At 800px and wider, keep the bill image sticky beside the list.
- [ ] On narrow screens, open a `dialog` as a bottom panel with the row name, amount and highlighted bill.
- [ ] Ignore any response whose `requestNo` is no longer the latest.
- [ ] Check at 360px wide: no sideways scrolling, and keyboard focus is visible.
- [ ] Upload the sample bill: ₹1234 and 10 January 2027 appear before any audio. Commit: `redesign bill screen`.

## Task 4: Main audio

**Files:** modify `static/app.js`, `static/styles.css`.

**Consumes:** `current.scanId`, `/api/speak` with label `A`.

**Produces:** `loadClip(label) -> Promise<string>`, returning an audio data URL.

- [ ] After the bill appears, show `Making the audio` and request A.
- [ ] Show one play button and label the voice as AI-generated.
- [ ] On failure, keep the bill and show `Try the audio again`.
- [ ] Test by stopping the server after the bill appears. Commit: `add bill audio`.

## Task 5: Voice Lab

**Files:** modify `static/index.html`, `static/app.js`, `static/styles.css`.

**Consumes:** `loadClip`, `voice_lab`, `/api/feedback`.

- [ ] Keep the section closed until tapped, and request B only then.
- [ ] Show players A and B with the three ticks, `Which was clearer?` and an optional comment.
- [ ] Add an unticked box: `Share the spoken text with Sarvam. It includes amounts and the provider name.`
- [ ] Reveal the model names only after the vote is saved.
- [ ] Vote once on the sample bill and check `/api/results`. Commit: `add blind voice comparison`.

## Task 6: Test and ship

**Files:** modify `README.md`.

- [ ] Ask three or more people to scan the sample bill on their phones, and note where they hesitate.
- [ ] Try a tilted photo of the printed sample bill.
- [ ] Ask Sarvam about sharing Pro audio. Keep the public link Flash only until they agree.
- [ ] Write the README: problem, how it works, screenshots, run steps, what the voice test showed, and its limits.
- [ ] Record a 90-second demo, then submit on the 30th with a final commit and post.

**If time runs short:** drop the sticky desktop preview and the comment field first. Keep the bill stub, the audio and the blind vote.

## Phase 2: full Hisab feature set

Starts from the current MVP, with Phase 1 tasks done. Each phase must work and be deployed before the next begins.

### Coverage

| Feature | Now | Work | Task |
| --- | --- | --- | --- |
| Smart scanner | Partial | Bill date, period, units | 7 |
| Math check | New | Compare charges with total | 8 |
| Evidence Lens and confidence | Partial | Zoom, review states, corrections | 9 |
| Listen Along | New | Audio per field with highlight | 10 |
| Multilingual explanation | Partial | Glossary | 10 |
| Privacy | Partial | Notice, delete, clean logs | 11 |
| Voice Lab and report | Partial | Ratings and export | 12 |
| Share card and reminder | New | Image and calendar file | 13 |
| Bill comparison | New | Two scans side by side | 14 |

### Engineering rules

- Money is calculated and compared in Python with `Decimal`, never by a language model.
- A missing value stays `null`. It is never treated as zero.
- Explanations state what changed, not why.
- Every new route has a test with Sarvam calls replaced.
- Run one server worker, since scans live in memory.

### Task 7: Richer extraction (26 Dec)

**Files:** `main.py`, `static/app.js`, `tests/test_app.py`.

- [ ] Add `bill_date`, `billing_period` and `units_kwh` to the schema.
- [ ] Add `credit` to the allowed charge kinds, and ask for credits as negative amounts.
- [ ] Show units and period only when found.
- [ ] Test `test_missing_units_stays_null`. Check the sample returns 186 units. Commit.

### Task 8: Math check (26 Dec)

**Files:** `billing.py`, `main.py`, `tests/test_app.py`.

**Produces:** `check_total(charges: list, total) -> {status, difference}`, where status is `match`, `mismatch` or `unknown`. Allow a ₹1 rounding gap. Any missing amount or total gives `unknown`.

- [ ] Test the sample (80, 837, 37, 40, 215, 25 against 1234) as `match`, a ₹50 gap as `mismatch`, a credit line, and a `null` amount.
- [ ] Implement, add `math` to the scan response, and show “These lines don’t add up to the total” on mismatch. Commit.

### Task 9: Trust and corrections (26 Dec)

**Files:** `main.py`, `static/app.js`, `static/styles.css`.

**Produces:** `POST /api/correct` taking `scan_id`, `field`, `value` and returning `bill` and `math`.

- [ ] Mark fields `Check on bill` below 0.7 confidence and `Not found` when null. Use words, not colour alone.
- [ ] Add zoom to the highlighted source.
- [ ] Allow correcting amount and date, label it `Edited by you`, and clear cached audio.
- [ ] Refuse corrections after a vote, so the voted script stays fixed.
- [ ] Test `test_correction_clears_audio` and `test_no_correction_after_vote`. Commit.

### Task 10: Listen Along and glossary (27 Dec)

**Files:** `main.py`, `static/app.js`, `tests/test_app.py`.

**Produces:** `segments(bill) -> list of {field, text}`. Scan returns translated segments. `/api/speak` also takes `segment: int` and caches each clip. Voice Lab uses the same segments joined in order.

- [ ] Test `test_segments_follow_bill_order` and `test_segment_audio_is_cached`.
- [ ] Play clips in sequence and highlight each `field` while its clip plays.
- [ ] Stop playback on a new upload or correction.
- [ ] Add a fixed glossary for fixed charge, energy charge, late fee and billing period in three languages, checked by a speaker of each. Commit.

### Task 11: Privacy (28 Dec)

**Files:** `main.py`, `static/index.html`, `static/app.js`.

- [ ] Before upload, say the bill is sent to Sarvam for processing.
- [ ] Add `DELETE /api/scan/{scan_id}` and a `Delete this scan` button. Say it removes the app’s copy, not Sarvam’s.
- [ ] Log status codes and request IDs only, never bill text or error bodies.
- [ ] Test `test_deleted_scan_is_404`. Commit.

### Task 12: Voice report (28 Dec)

**Files:** `main.py`, `static/app.js`, `tests/test_app.py`.

- [ ] Keep the three ticks. Add optional 1 to 5 ratings for clarity, pronunciation, naturalness and pacing, plus an issue category.
- [ ] Add `GET /api/report.csv`, requiring an `ADMIN_TOKEN` header, with model, voice, language and ratings.
- [ ] Prefix comment cells starting with `=`, `+`, `-` or `@` with an apostrophe.
- [ ] Test `test_report_needs_token` and `test_csv_escapes_formulas`. Commit.

### Task 13: Share card and reminder (29 Dec)

**Files:** `static/share.js`, `static/app.js`.

- [ ] Draw a card on a canvas using only amount, due date and units. No provider, name or bill image.
- [ ] Preview it before download.
- [ ] Offer a calendar `.ics` file for the due date, only when the date parses. Commit.

### Task 14: Bill comparison (29 Dec)

**Files:** `billing.py`, `main.py`, `static/app.js`.

**Produces:** `POST /api/compare` taking `previous_id` and `current_id`, returning changes in total, units and each charge.

- [ ] Match charges by lower-cased, trimmed name. Show unmatched ones as new or gone.
- [ ] Give no percentage when the earlier value is zero or missing.
- [ ] Warn when providers differ.
- [ ] Test `test_compare_new_charge` and `test_compare_zero_baseline`. Commit.

### Release gate (30 Dec)

- [ ] All tests pass and the live link works on a phone.
- [ ] The sample bill runs from upload to vote.
- [ ] The README lists only features that work.
- [ ] Pro audio stays off the public link unless Sarvam has approved it.

**Cut order if late:** bill comparison, share card and reminder, extra ratings, corrections. Anything unfinished is removed from the screen, not left half working. No new features on the 30th.
