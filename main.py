import base64, csv, datetime, io, json, os, random, re, secrets, textwrap, time, uuid, wave
from pathlib import Path
from typing import Literal
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sarvamai import SarvamAI
from billing import check_total, compare_bills, days_left, to_decimal

ROOT = Path(__file__).parent
LOG = ROOT / "results.jsonl"
STATIC_DIR = ROOT / "static"
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))

load_dotenv(ROOT / ".env")
KEY = os.getenv("SARVAM_API_KEY", "")
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")
TTS_MODELS = [
    m.strip()
    for m in (os.getenv("TTS_MODELS") or "bulbul:v4-flash,bulbul:v4-pro").split(",")
    if m.strip()
]
client = SarvamAI(api_subscription_key=KEY)
app = FastAPI()
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

VOICES = {
    "en-IN": "simran_en_customer",
    "hi-IN": "aparna_hi_customer",
    "od-IN": "aparna_hi_customer",
}
DAILY_LIMIT = 15
MAX_SCANS = 50
used = {}
# shortcut: in-memory 50-scan cache clears on restart, move to shared store if running multiple workers
scans = {}


def text_field(d):
    return {"type": "string", "description": d}


def num_field(d):
    return {"type": "number", "description": d}


SCHEMA = {
    "type": "object",
    "properties": {
        "provider": text_field("Company that issued the bill"),
        "bill_date": text_field("Date the bill was issued, like 20 December 2026"),
        "billing_period": text_field("Billing cycle or month covered, like November 2026"),
        "due_date": text_field("Last date to pay, like 15 January 2027"),
        "units_kwh": num_field("Electricity units consumed in kWh, if printed"),
        "total_amount": num_field("Total amount payable by the due date, in INR"),
        "late_fee": num_field("Late payment charge printed on the bill, in INR"),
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
                        "One word: basic, usage, tax, extra or credit. "
                        "extra means add-ons, penalties, arrears or other fees; "
                        "credit means rebates, discounts or negative adjustments"
                    ),
                },
            },
        },
    },
}


def extract(name, data, mime):
    job = client.doc_ai.extract(
        file=[(name, data, mime)], schema=json.dumps(SCHEMA), language="en-IN"
    )
    for _ in range(40):
        status = client.doc_ai.get_status(job_id=job.job_id).status
        if status in ("completed", "partially_completed"):
            return client.doc_ai.get_results(job_id=job.job_id)
        if status in ("failed", "rejected"):
            break
        time.sleep(3)
    raise HTTPException(502, "Could not read the bill. Try a clearer photo.")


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
    r = httpx.post(
        f"https://api.sarvam.ai/{path}",
        json=body,
        headers={"api-subscription-key": KEY},
        timeout=90,
    )
    if r.status_code != 200:
        # Status and request ID only: error bodies can echo bill text.
        print(path, r.status_code, request_id(r))
        raise HTTPException(502, "Sarvam could not create the summary.")
    return r.json()


def segments(b: dict) -> list[dict]:
    out = [
        {
            "field": "provider",
            "text": f"This is your bill from {b.get('provider') or 'your provider'}.",
        }
    ]
    total, due = b.get("total_amount"), b.get("due_date")
    out.append(
        {
            "field": "total_amount",
            "text": (
                f"The total amount is {total} rupees."
                if total is not None
                else "I could not find the total amount."
            ),
        }
    )
    out.append(
        {
            "field": "due_date",
            "text": f"Pay it by {due}." if due else "I could not find the due date.",
        }
    )
    if b.get("late_fee") is not None:
        out.append(
            {
                "field": "late_fee",
                "text": f"If you pay late, the extra fee is {b['late_fee']} rupees.",
            }
        )
    if b.get("billing_period"):
        out.append(
            {
                "field": "billing_period",
                "text": f"The billing period is {b['billing_period']}.",
            }
        )
    if b.get("units_kwh") is not None:
        out.append(
            {
                "field": "units_kwh",
                "text": f"You used {b['units_kwh']} units.",
            }
        )
    shown = 0
    for i, c in enumerate(b.get("charges") or []):
        if (c.get("kind") or "").lower() == "extra":
            out.append(
                {
                    "field": f"charges.{i}",
                    "text": f"Look carefully at {c.get('description')}, {c.get('amount')} rupees.",
                }
            )
            shown += 1
            if shown >= 4:
                break
    return out


def summarise(b):
    return " ".join(s["text"] for s in segments(b))[:900]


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
    out = io.BytesIO()
    with wave.open(out, "wb") as joined:
        for i, part in enumerate(chunks(text)):
            r = post(
                "text-to-speech",
                {
                    "text": part,
                    "language_code": lang,
                    "model": model,
                    "speaker": VOICES[lang],
                    "pace": 0.9,
                },
            )
            if r.get("warnings"):
                print("text-to-speech warnings", model, r.get("request_id"))
            with wave.open(io.BytesIO(base64.b64decode(r["audios"][0]))) as clip:
                if i == 0:
                    joined.setparams(clip.getparams())
                joined.writeframes(clip.readframes(clip.getnframes()))
    return base64.b64encode(out.getvalue()).decode()


def get_scan(scan_id: str):
    scan = scans.get(scan_id)
    if not scan:
        raise HTTPException(404, "Scan the bill again.")
    return scan


def translate_text(text: str, lang: str) -> str:
    return post(
        "translate",
        {
            "input": text,
            "source_language_code": "en-IN",
            "target_language_code": lang,
            "model": "mayura:v1",
            "mode": "formal",
        },
    )["translated_text"]


def build_segments(bill: dict, lang: str) -> list[dict]:
    segs = segments(bill)
    if lang == "en-IN" or not segs:
        return segs
    batched = translate_text("\n".join(s["text"] for s in segs), lang)
    parts = [p.strip() for p in batched.splitlines() if p.strip()]
    if len(parts) == len(segs):
        return [{"field": s["field"], "text": t} for s, t in zip(segs, parts)]
    return [
        {"field": s["field"], "text": translate_text(s["text"], lang)} for s in segs
    ]


@app.get("/")
def home():
    return FileResponse(STATIC_DIR / "landing.html")


@app.get("/app")
def scanner_app():
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/scan")
def scan(file: UploadFile = File(...), lang: str = Form("hi-IN")):
    if lang not in VOICES:
        raise HTTPException(400, "Unsupported language.")
    data = file.file.read(5_000_001)
    if len(data) > 5_000_000:
        raise HTTPException(413, "Image is too large.")
    today = datetime.datetime.now(IST).date()
    if used.get(today, 0) >= DAILY_LIMIT:
        raise HTTPException(429, "Today's demo limit is reached.")
    used[today] = used.get(today, 0) + 1

    res = extract("bill.jpg", data, "image/jpeg")
    bill = dict(res.result or {})
    for k in (
        "provider",
        "bill_date",
        "billing_period",
        "due_date",
        "units_kwh",
        "total_amount",
        "late_fee",
    ):
        bill.setdefault(k, None)
    for k in ("units_kwh", "total_amount", "late_fee"):
        if bill.get(k) == "":
            bill[k] = None
    segs = build_segments(bill, lang)
    summary = " ".join(s["text"] for s in segs)[:900]

    pool = list(TTS_MODELS[:2])
    random.shuffle(pool)
    models = dict(zip(("A", "B"), pool))
    scan_id = uuid.uuid4().hex
    while len(scans) >= MAX_SCANS:
        scans.pop(next(iter(scans)))
    scans[scan_id] = {
        "bill": bill,
        "lang": lang,
        "segments": segs,
        "summary": summary,
        "models": models,
        "audio": {},
    }
    return {
        "scan_id": scan_id,
        "bill": bill,
        "notes": res.annotations or {},
        "segments": segs,
        "summary": summary,
        "days_left": days_left(bill.get("due_date"), today),
        "math": check_total(bill.get("charges"), bill.get("total_amount")),
        "voice_lab": len(models) > 1,
    }


@app.delete("/api/scan/{scan_id}")
def delete_scan(scan_id: str):
    if scans.pop(scan_id, None) is None:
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


@app.post("/api/speak")
def speak_clip(req: SpeakRequest):
    scan = get_scan(req.scan_id)
    model = scan["models"].get(req.label)
    if not model:
        raise HTTPException(404, "Voice not available.")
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
        scan["audio"][key] = speak(text, scan["lang"], model)
    return {"audio": scan["audio"][key]}


MAX_CORRECTIONS = 3


class Correction(BaseModel):
    scan_id: str
    field: Literal["total_amount", "due_date"]
    value: float | int | str


@app.post("/api/correct")
def correct(req: Correction):
    scan = get_scan(req.scan_id)
    if scan.get("voted"):
        raise HTTPException(409, "Cannot edit a bill after voting.")
    bill = scan["bill"]
    if req.field == "total_amount":
        dec = to_decimal(req.value)
        if dec is None or dec < 0:
            raise HTTPException(400, "Enter a valid amount.")
        old_dec = to_decimal(bill.get("total_amount"))
        unchanged = old_dec is not None and old_dec == dec
        new_val = int(dec) if dec == dec.to_integral_value() else float(dec)
    else:
        if isinstance(req.value, bool) or not str(req.value).strip():
            raise HTTPException(400, "Enter a due date.")
        new_val = str(req.value).strip()[:80]
        unchanged = bill.get("due_date") == new_val

    today = datetime.datetime.now(IST).date()
    if unchanged:
        return {
            "bill": bill,
            "math": check_total(bill.get("charges"), bill.get("total_amount")),
            "days_left": days_left(bill.get("due_date"), today),
            "segments": scan["segments"],
            "summary": scan["summary"],
            "changed": False,
        }

    if scan.get("corrections", 0) >= MAX_CORRECTIONS:
        raise HTTPException(429, "Correction limit reached for this bill.")

    scan["corrections"] = scan.get("corrections", 0) + 1
    bill[req.field] = new_val
    scan["segments"] = build_segments(bill, scan["lang"])
    scan["summary"] = " ".join(s["text"] for s in scan["segments"])[:900]
    scan["audio"].clear()
    return {
        "bill": bill,
        "math": check_total(bill.get("charges"), bill.get("total_amount")),
        "days_left": days_left(bill.get("due_date"), today),
        "segments": scan["segments"],
        "summary": scan["summary"],
        "changed": True,
    }


class Caught(BaseModel):
    amount: bool = False
    date: bool = False
    names: bool = False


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


@app.post("/api/feedback")
def feedback(v: Feedback):
    scan = get_scan(v.scan_id)
    if scan.get("voted"):
        raise HTTPException(409, "You've already voted on this bill.")
    if "B" not in scan["models"]:
        raise HTTPException(404, "Voice comparison is disabled.")
    entry = {
        "lang": scan["lang"],
        "voice": VOICES[scan["lang"]],
        "models": scan["models"],
        "winner": v.winner,
        "caught": v.caught.model_dump(),
        "ratings": v.ratings.model_dump(),
        "comment": v.comment.strip()[:300],
    }
    if v.share_script:
        entry["script"] = scan["summary"]
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    scan["voted"] = True
    return {"models": scan["models"]}


@app.get("/api/results")
def results():
    totals = {}
    lines = LOG.read_text(encoding="utf-8").splitlines() if LOG.exists() else []
    for line in lines:
        if not line.strip():
            continue
        v = json.loads(line)
        if "models" in v:
            for label, model in v["models"].items():
                t = totals.setdefault(
                    f"{model} {v['lang']}",
                    {"votes": 0, "preferred": 0, "amount": 0, "date": 0, "names": 0},
                )
                t["votes"] += 1
                t["preferred"] += int(v.get("winner") == label)
                for k in ("amount", "date", "names"):
                    t[k] += int(bool(v["caught"][label][k]))
        elif "model" in v:
            t = totals.setdefault(
                f"{v['model']} {v['lang']}",
                {"votes": 0, "preferred": 0, "amount": 0, "date": 0, "names": 0},
            )
            t["votes"] += 1
            for k in ("amount", "date", "names"):
                t[k] += int(bool(v.get(k)))
    return totals


def safe_cell(value) -> str:
    text = "" if value is None else str(value)
    # Stop spreadsheets from running cells as formulas.
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@app.get("/api/report.csv")
def report(x_admin_token: str | None = Header(None)):
    if not ADMIN_TOKEN or not secrets.compare_digest(x_admin_token or "", ADMIN_TOKEN):
        raise HTTPException(403, "Admin token required.")
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(
        ["model", "voice", "language", "label", "preferred", "caught_amount",
         "caught_date", "caught_names", *RATING_KEYS, "issue", "comment"]
    )
    lines = LOG.read_text(encoding="utf-8").splitlines() if LOG.exists() else []
    for line in lines:
        if not line.strip():
            continue
        v = json.loads(line)
        if "models" not in v:
            continue  # shortcut: legacy single-model rows lack ratings, skipped from CSV
        for label, model in v["models"].items():
            caught = v.get("caught", {}).get(label, {})
            rating = (v.get("ratings") or {}).get(label) or {}
            preferred = "same" if v.get("winner") == "same" else v.get("winner") == label
            w.writerow(
                [safe_cell(model), safe_cell(v.get("voice") or VOICES.get(v["lang"])),
                 safe_cell(v["lang"]), label, preferred,
                 caught.get("amount"), caught.get("date"), caught.get("names"),
                 *(rating.get(k) for k in RATING_KEYS), safe_cell(rating.get("issue")),
                 safe_cell(v.get("comment"))]
            )
    return Response(
        out.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="voice-report.csv"'},
    )
