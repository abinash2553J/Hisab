# Hisab — Implementation Brief for Latest Commit Findings

**Repository:** `abinash2553J/Hisab`  
**Reviewed commit:** `181c7b66712d30d82c6c4df15d7f01fb99f5bb16`  
**Commit message:** `feat: implement Hisab bill redesign with voice lab and audio features`  
**Review scope:** targeted code review of the commit's backend, calculator, storage, upload validation, audio handling, frontend and tests.  
**Goal:** fix seven concrete correctness, resilience and privacy issues without undoing the redesign or replacing existing Sarvam integrations.

## Non-negotiable project constraints

1. Preserve **both** configured TTS models: `bulbul:v4-flash` and `bulbul:v4-pro`.
2. Preserve Sarvam Document AI and Mayura integrations.
3. Do not substitute another TTS model for either configured model.
4. Keep Flash and Pro generation independent; a failure in one must not block the other.
5. Do not claim a bill is verified merely because extracted values add up. Distinguish arithmetic reconciliation from source-document correctness.
6. Do not persist bill text or spoken summaries unless the retention purpose and user's consent are explicit.
7. Do not deploy or change production secrets/settings without authorization.
8. Do not claim tests pass unless they were actually executed.

## Executive summary

The commit is a substantial improvement: it adds a modular backend, deterministic `Decimal` calculation, confidence/evidence metadata, persistent SQLite rate limits and votes, upload/audio validation, a blind voice lab, and a redesigned frontend. Keep this work.

Fix these findings before treating the current branch as release-ready:

| ID | Priority | Finding | Primary area |
|---|---|---|---|
| H-01 | P0 | Subtotal/tax classification can create a false mismatch | `services/bill_calculator.py` |
| H-02 | P0 | Arithmetic MATCH ignores extraction confidence | `main.py`, `services/bill_extractor.py`, calculator/UI |
| H-03 | P1 | Mayura failure can block the otherwise successful scan | `main.py` |
| H-04 | P1 | Retention consent and delete behavior are inconsistent | `main.py`, `services/storage.py`, `static/index.html` |
| H-05 | P1 | `HISAB_DB_PATH` is read before `.env` is loaded | `main.py` |
| H-06 | P1 | Full image decoding is optional and Pillow is not declared | `services/upload_validator.py`, `requirements.txt` |
| H-07 | P1 | Correction updates can partially mutate state on failure | `main.py`, `services/storage.py` |

The commit's test files were reviewed, but the test suite was **not executed during this review**. No push workflow run was visible for this commit. Add/run CI before declaring the changes verified.

---

# H-01 — Correct subtotal and tax reconciliation

**Priority:** P0 — financial correctness  
**Files:** `services/bill_calculator.py`, `tests/test_calculator.py`  
**Relevant code:** `verify_bill()`, especially the subtotal/component selection around lines 162–185 in the reviewed commit.

### Problem

The calculator currently treats any extracted `tax` line as a base component when deciding whether to exclude a subtotal. A tax line alone does not prove that all pre-tax components have been extracted. Conversely, a subtotal may already include tax. Without knowing the subtotal's meaning, blindly adding or dropping rows can produce a false `MATCH` or `MISMATCH`.

Example edge case:

| Extracted line | Amount |
|---|---:|
| Total Current Charges | ₹1,000 |
| Electricity Duty | ₹180 |
| Printed payable total | ₹1,180 |

Current behavior may exclude the ₹1,000 subtotal because the tax row counts as a base component, then compare ₹180 with ₹1,180. In a different bill, adding both values could double-count tax if the subtotal is tax-inclusive.

### Required implementation

1. Model the distinction between component lines, pre-tax subtotal, tax-inclusive subtotal, taxes, previous balance, payments, credits, adjustments and grand total.
2. Do not infer that a subtotal includes or excludes tax solely from the word `subtotal`.
3. Use explicit structured fields/labels when the bill provides them. If the relationship between subtotal and tax is ambiguous, return `INSUFFICIENT_DATA`.
4. Preserve the existing `Decimal` calculations and ₹1 tolerance unless a documented bill-specific rule requires otherwise.
5. Return an explanation and excluded-line reasons that let the UI explain which rows were used and which were not.
6. Do not use an LLM to perform arithmetic.

### Required tests

- Subtotal excludes tax + separate tax line + payable total.
- Subtotal includes tax + separate tax line (must not silently double-count).
- Component lines plus a subtotal representing those same components (no double counting).
- Multiple subtotal rows with no reliable classification (unknown if ambiguous).
- Previous balance, payment, discount, credit and adjustment cases continue to work.
- Existing fixture/sample bill reconciliation remains correct.

### Acceptance criteria

- Ambiguous subtotal/tax relationships return `INSUFFICIENT_DATA`, not a guessed result.
- Known arithmetic relationships calculate correctly.
- No false `MATCH` is emitted due to row classification assumptions.
- Tests assert both calculated values and the `excluded_lines` reasons.

---

# H-02 — Make reconciliation confidence-aware

**Priority:** P0 — trust and correctness  
**Files:** `main.py`, `services/bill_extractor.py`, `services/bill_calculator.py`, `static/app.js`, `static/index.html`, tests.

### Problem

`main.py` currently calculates `math_res = verify_bill(bill)` separately from `assess_confidence(bill, annotations)`. The resulting UI may display a green arithmetic match even when the OCR confidence for the total or one or more important charge values is low or unavailable.

A mathematical match among extracted values does not prove that the extracted values accurately represent the source bill.

### Required implementation

1. Keep the deterministic arithmetic engine separate from confidence assessment.
2. Add a confidence-aware verification layer that consumes both the arithmetic result and confidence metadata.
3. Define critical inputs: printed total and each charge amount/description that participates in the calculation. Include supporting fields such as previous balance, payment, tax or discount when used.
4. If a critical input has low confidence, or confidence is missing/unknown where a confidence score is expected, do not display a definitive green verified state. Return a review/insufficient-confidence state.
5. Distinguish these concepts in API/UI wording:
   - `Arithmetic reconciles`: extracted line items add up within tolerance.
   - `Source values need review`: one or more relevant values have low/unknown confidence.
   - `Bill is verified`: do not make this claim based only on extraction plus arithmetic.
6. Preserve the raw arithmetic result for debugging/evaluation, but expose a separate user-facing confidence-aware status.
7. If the provider does not supply confidence for a field, show `Unknown`/`Review needed`; do not silently treat it as high confidence.

### Suggested response contract

```json
{
  "arithmetic": {
    "verification": "MATCH",
    "calculated_total": 1234,
    "printed_total": 1234,
    "difference": 0
  },
  "confidence_review": {
    "status": "REVIEW_REQUIRED",
    "fields": ["charges.2.amount"],
    "reason": "One or more values used in the calculation need review."
  },
  "display_status": "REVIEW_REQUIRED"
}
```

The exact field names may follow the existing API style, but the separation must remain clear.

### Required tests

- Arithmetic matches and all participating inputs have high confidence → eligible for matched display.
- Arithmetic matches but total confidence is low → review required.
- Arithmetic matches but one charge amount confidence is low → review required.
- Confidence missing for a value used in calculation → unknown/review, not high.
- Arithmetic mismatch with high confidence → discrepancy.
- Insufficient arithmetic data → insufficient data regardless of confidence.
- Frontend never renders a green verified state for review-required results.

### Acceptance criteria

A user can tell whether the arithmetic matched and whether the extracted source values are trustworthy. The UI does not overstate what the system has proven.

---

# H-03 — Isolate Mayura translation failures

**Priority:** P1 — resilience / core UX  
**Files:** `main.py`, `static/app.js`, tests.

### Problem

`build_segments()` calls Mayura during `/api/scan`. A translation exception can abort the route before the app returns the extracted bill, confidence information and arithmetic result. The OCR result may already be available, but the user sees a failed scan because a downstream optional step failed.

### Required implementation

1. Separate extraction/calculation success from translation success.
2. Catch translation failures at the orchestration boundary without discarding the bill, annotations, confidence or arithmetic result.
3. Return an explicit translation status and warning.
4. Provide a safe fallback:
   - Prefer showing the original-language/English explanation with a clear language label.
   - Do not speak English text using an Odia/Hindi voice while claiming it is an Odia/Hindi explanation.
   - If a fallback TTS language is offered, explicitly label it as fallback and pass the matching language code and speaker configuration.
5. Keep the Voice Lab behavior explicit when translation fails. Do not collect an evaluation as though both voices spoke the requested target-language script if they did not.
6. Provide a retry-translation action only if it can safely reuse the current scan/session; otherwise ask the user to scan again with a clear message.
7. Log only safe status/request metadata. Do not log bill text, API keys or raw error bodies.

### Required tests

- Document AI succeeds, Mayura succeeds → normal target-language summary.
- Document AI succeeds, Mayura returns 429 → bill/math still returned with translation warning.
- Document AI succeeds, Mayura times out → bill/math still returned.
- Translation returns empty or malformed payload → safe fallback.
- Voice Lab cannot mislabel fallback-language audio as target-language audio.
- Translation failure does not create a misleading evaluation record.

### Acceptance criteria

A temporary Mayura outage does not make a successful extraction unusable. The UI truthfully identifies the language of the available explanation and audio.

---

# H-04 — Correct consent, retention and deletion

**Priority:** P1 — privacy / user trust  
**Files:** `main.py`, `services/storage.py`, `static/index.html`, `static/app.js`, tests.

### Problems

1. `create_evaluation()` persists the spoken summary in the `evaluations` table for every scan, before the user opts into sharing/retaining the script for feedback.
2. The checkbox says “Share the spoken text with Sarvam”, but the code's `share_script` flag controls whether the script is retained in local evaluation/feedback records. Sarvam has already received relevant text during translation/TTS requests. The checkbox therefore describes the wrong action.
3. Deleting a voted scan scrubs `evaluations.summary` but does not scrub `feedback_votes.script` or a script copy already written to `results.jsonl`.
4. The README says deletion removes the app's copy, but the stored-vote script path can survive deletion.

### Required implementation

1. Update the checkbox copy so it accurately describes local retention for evaluation (for example: “Allow Hisab to retain the spoken explanation with this anonymous voice evaluation”). Avoid saying this prevents or initiates Sarvam processing.
2. Avoid persisting the script in SQLite before consent. Keep it in bounded active session memory if required for speech generation, then pass it to `record_vote()` only when the user explicitly consents.
3. Change the storage API so `record_vote()` receives an optional consented script explicitly. It must not automatically read the script from `evaluations.summary`.
4. On deletion, scrub script text from all app-controlled persistent stores, including `feedback_votes.script` and any legacy JSONL record. Preserve aggregate/non-identifying vote data only if the privacy policy explicitly says it survives deletion.
5. Prefer one authoritative persistent store. If JSONL remains for backward compatibility, make deletion/reconciliation deterministic and safe (atomic rewrite; do not silently leave stale copies).
6. Add a clear privacy notice distinguishing:
   - data sent to Sarvam for processing;
   - data temporarily held by Hisab to run the scan/audio;
   - data retained with feedback only if the user consents;
   - what “Delete this scan” deletes and what it cannot delete (including provider-side processing copies).
7. Ensure script data is not returned by aggregate `/api/results`.

### Required tests

- New scan does not persist spoken script before consent.
- Feedback without consent stores no script in DB or JSONL.
- Feedback with consent stores the script only in the intended record.
- Deleting an unvoted scan removes its evaluation/session data.
- Deleting a voted scan scrubs retained script data from every app-controlled store.
- Aggregate results never expose scripts.
- Checkbox label accurately describes local retention, not Sarvam upload.
- A failed delete operation does not falsely report success.

### Acceptance criteria

The user's consent matches the actual data operation. “Delete this scan” performs the deletion claimed by the UI for all app-controlled copies.

---

# H-05 — Load `.env` before reading environment configuration

**Priority:** P1 — deployment correctness  
**File:** `main.py`, tests.

### Problem

`DB_PATH` is initialized before `load_dotenv(ROOT / ".env")`. A `HISAB_DB_PATH` value that exists only in `.env` is therefore ignored, even though other values such as `SARVAM_API_KEY` are loaded afterward.

### Required implementation

1. Establish `ROOT`.
2. Load `.env`.
3. Only then read `HISAB_DB_PATH`, API key, admin token, rate limits and model configuration.
4. Consider centralizing environment parsing in a small settings module/function so import-time configuration is testable.
5. Validate malformed integer limits at startup with an actionable error rather than an unclear crash.
6. Keep `bulbul:v4-flash` and `bulbul:v4-pro` in the default TTS model list.

### Required tests

- `HISAB_DB_PATH` from `.env` is honored.
- Process environment variables override `.env` according to the documented policy.
- Missing `.env` does not break startup when required values are supplied via process environment.
- Invalid numeric rate-limit configuration produces a clear startup/configuration error.

### Acceptance criteria

The configured database path is the same path the running process reports and uses. Configuration source precedence is documented and tested.

---

# H-06 — Require full image decoding

**Priority:** P1 — upload safety / deployment consistency  
**Files:** `services/upload_validator.py`, `requirements.txt`, tests.

### Problem

Pillow is imported as optional, but it is not in `requirements.txt`. If it is absent, Hisab falls back to custom structural validators. These validators check signatures, dimensions and selected file structures, but they do not fully decode all JPEG/WebP compressed pixel data. This means behavior and protection differ between deployments.

### Required implementation

1. Add a tested, pinned Pillow dependency.
2. Make Pillow image decoding mandatory in the deployed application. Do not silently skip full decoding.
3. Validate file signature and allowed formats first, then use Pillow to verify and fully load the image.
4. Re-open after `verify()` when required by Pillow's API, then call `load()` to force decoding.
5. Enforce the existing 5 MB, 8192-pixel-per-dimension and 25 MP limits consistently.
6. Treat decompression-bomb warnings/errors as rejected uploads.
7. Normalize and return a safe filename/MIME type from the detected image format; never trust the client filename/MIME.
8. Keep error messages user-safe and avoid exposing parser internals.

### Required tests

- Valid JPEG, PNG and WebP fully decode.
- Truncated/corrupt JPEG, PNG and WebP are rejected.
- A valid header with corrupt compressed pixel data is rejected.
- Incorrect client MIME/extension does not change detected format.
- Oversized byte length and excessive dimensions/pixel count are rejected.
- Test behavior is the same in a clean environment installed from `requirements.txt`.

### Acceptance criteria

No deployment can accidentally run with the weaker optional validation path. Only fully decodable supported images reach Document AI.

---

# H-07 — Make bill corrections atomic

**Priority:** P1 — state integrity  
**Files:** `main.py`, `services/storage.py`, tests.

### Problem

`/api/correct` mutates `scan["bill"]` and increments the correction counter before rebuilding translated summary segments. If Mayura or another downstream step fails, the request can return an error after the in-memory bill has already changed. The handler also catches a storage lookup error while checking whether the evaluation has been voted on and continues, which can permit an edit when the vote state is uncertain. Finally, failure to persist the updated summary is logged and ignored, potentially leaving DB state inconsistent with in-memory state and later feedback.

### Required implementation

1. Validate the proposed correction without mutating live state.
2. Build a deep/shallow-safe candidate bill copy and calculate candidate math/confidence/usage.
3. Rebuild summary segments for the candidate before committing the change.
4. If translation is unavailable, apply the translation-fallback policy from H-03 without losing the candidate or mislabeling the language.
5. Check vote/lock state fail-closed: a storage error must return a safe 503 rather than being ignored.
6. Persist the updated summary/session metadata successfully before replacing the live in-memory scan state, or design a transaction that makes persistence and memory update consistent.
7. Increment the correction count only after successful commit.
8. Clear cached audio only after a successful correction commit.
9. Preserve the existing maximum of three real changes per scan and the post-vote edit lock.
10. Consider validating corrected due dates with accepted date formats. Do not accept arbitrary malformed strings as a valid countdown date.

### Required tests

- Valid correction updates bill, math, summary, confidence, DB summary and clears audio.
- A translation failure leaves the original bill, correction count, DB summary and audio cache unchanged (or follows the documented safe fallback atomically).
- A database read failure while checking vote status returns 503 and does not mutate anything.
- A database write failure leaves in-memory state unchanged.
- A voted scan rejects correction.
- Unchanged value does not consume the correction limit.
- Fourth real correction is rejected after three successful changes.
- Invalid amount/date is rejected without mutation.

### Acceptance criteria

A failed correction has no partial side effects. A successful correction updates all dependent state consistently.

---

# Cross-cutting regression and release requirements

## Preserve dual-model voice evaluation

- `MODELS` continues to include `bulbul:v4-flash` and `bulbul:v4-pro`.
- `TTS_MODELS` configuration is validated; reject unknown or duplicate model IDs without silently substituting another model.
- Generate each model independently.
- Preserve randomized A/B labels and reveal model names only after a vote is saved.
- Keep exact model and voice configuration in the evaluation record.
- When Odia speaker configuration differs between models, disclose that the evaluation compares model-plus-voice configurations, not model weights alone. Do not hide this methodological limitation.

## Automated testing

Use mocked Sarvam calls in unit tests to avoid API-credit use. Add regression tests for all seven findings. Then run:

```bash
python -m pip install -r requirements.txt
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Also run syntax/import checks and a frontend smoke check. Add GitHub Actions that installs dependencies and runs the test suite on pushes and pull requests. Do not claim success until CI and local results are visible.

## Staged implementation order

### Batch 1 — Financial correctness and trust

1. H-01 subtotal/tax logic.
2. H-02 confidence-aware reconciliation.

**Gate:** calculator tests and UI status tests pass. No false green match for ambiguous or low-confidence inputs.

### Batch 2 — Failure isolation and transactional state

3. H-03 Mayura graceful degradation.
4. H-07 atomic correction workflow.

**Gate:** mocked translation and database failures do not destroy a completed scan or partially mutate a correction.

### Batch 3 — Privacy and configuration

5. H-04 consent/retention/deletion.
6. H-05 environment loading.

**Gate:** privacy tests pass and custom DB path is honored.

### Batch 4 — Upload hardening and CI

7. H-06 mandatory image decoding.
8. Run the full suite and add CI.

**Gate:** clean install, all tests pass, CI green, sample bill works end to end.

## Required agent reporting format

After each batch, report:

| Field | Required evidence |
|---|---|
| Finding IDs | Which H-IDs were addressed |
| Files changed | Exact repository paths |
| Behavior changed | Before/after summary |
| Tests added | Test names and purpose |
| Tests executed | Exact command(s) |
| Result | Actual passed/failed counts and failures |
| Remaining risks | Explicit unresolved items |
| Deployment | State whether deployed; default is not deployed |

Do not mark an item complete based only on code edits. It is complete only when the regression test demonstrates the acceptance criteria.

---

# Copy-ready coding-agent instruction

You are working in the existing `abinash2553J/Hisab` repository. Implement the seven findings in this brief incrementally. First inspect the current branch and source files; do not assume line numbers have remained unchanged. Preserve the existing product redesign, Sarvam Document AI, Mayura, `bulbul:v4-flash` and `bulbul:v4-pro`. Do not rewrite the project from scratch or remove either TTS model.

Work in the four batches defined above. For every finding, add a regression test before or alongside the fix. Use deterministic Python `Decimal` logic for bill calculations. Treat uncertain subtotal/tax relationships and low-confidence calculation inputs conservatively. Isolate Mayura failures so extracted bill data remains available. Make corrections atomic. Align consent text with the actual data-retention behavior and scrub app-controlled copies on deletion. Load `.env` before reading settings. Require full image decoding using a declared dependency. Keep API keys and bill text out of logs and public responses.

Use mocked Sarvam calls in unit tests. Run the full test suite after each batch. Inspect the final diff for unintended changes. Do not deploy, rotate credentials or alter production environment settings without explicit authorization. Preserve truthful limitations in README and demo copy. Report exact files changed, tests executed and actual outcomes. Never claim an unrun test passed.

**Definition of done:** all seven findings meet their acceptance criteria; both Bulbul models remain configured and independently evaluated; full automated tests pass; CI is green; a real sample bill completes upload → extraction → confidence review → arithmetic check → explanation → audio/Voice Lab without data loss; privacy/deletion wording matches implementation.
