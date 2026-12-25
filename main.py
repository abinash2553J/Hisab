import json, os, time, datetime
from pathlib import Path
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sarvamai import SarvamAI
import base64, io, random, re, textwrap, wave
from pydantic import BaseModel

MODELS = ["bulbul:v4-flash", "bulbul:v4-pro"]
LOG = Path(__file__).with_name("results.jsonl")

load_dotenv(Path(__file__).with_name(".env"))
KEY = os.environ["SARVAM_API_KEY"]
client = SarvamAI(api_subscription_key=KEY)
app = FastAPI()

VOICES = {"en-IN": "simran_en_customer", "hi-IN": "aparna_hi_customer",
          "od-IN": "aparna_hi_customer"}
DAILY_LIMIT = 15
used = {}

def text_field(d):
    return {"type": "string", "description": d}

def num_field(d):
    return {"type": "number", "description": d}

SCHEMA = {"type": "object", "properties": {
    "provider": text_field("Company that issued the bill"),
    "due_date": text_field("Last date to pay, like 15 January 2027"),
    "total_amount": num_field("Total amount payable by the due date, in INR"),
    "late_fee": num_field("Late payment charge printed on the bill, in INR"),
    "charges": {"type": "array", "description": "Each charge line on the bill",
        "items": {"type": "object", "properties": {
            "description": text_field("Charge name as printed"),
            "amount": num_field("Amount in INR"),
            "kind": text_field("One word: basic, usage, tax or extra. "
                "extra means add-ons, penalties, arrears or other fees")}}}}}

def extract(name, data, mime):
    job = client.doc_ai.extract(file=[(name, data, mime)],
                                schema=json.dumps(SCHEMA), language="en-IN")
    for _ in range(40):
        status = client.doc_ai.get_status(job_id=job.job_id).status
        if status in ("completed", "partially_completed"):
            return client.doc_ai.get_results(job_id=job.job_id)
        if status in ("failed", "rejected"):
            break
        time.sleep(3)
    raise HTTPException(502, "Could not read the bill. Try a clearer photo.")

def post(path, body):
    r = httpx.post(f"https://api.sarvam.ai/{path}", json=body,
                   headers={"api-subscription-key": KEY}, timeout=90)
    if r.status_code != 200:
        print(path, r.status_code, r.text)
        raise HTTPException(502, "Sarvam could not create the summary.")
    return r.json()

def summarise(b):
    parts = [f"This is your bill from {b.get('provider') or 'your provider'}."]
    total, due = b.get("total_amount"), b.get("due_date")
    parts.append(f"The total amount is {total} rupees." if total is not None
                 else "I could not find the total amount.")
    parts.append(f"Pay it by {due}." if due
                 else "I could not find the due date.")
    if b.get("late_fee"):
        parts.append(f"If you pay late, the extra fee is {b['late_fee']} rupees.")
    extras = [c for c in b.get("charges") or []
              if (c.get("kind") or "").lower() == "extra"]
    if extras:
        items = ", ".join(f"{c.get('description')}, {c.get('amount')} rupees"
                          for c in extras[:4])
        parts.append(f"Look carefully at these charges: {items}.")
    return " ".join(parts)[:900]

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
            r = post("text-to-speech", {
                "text": part, "language_code": lang, "model": model,
                "speaker": VOICES[lang], "pace": 0.9})
            if r.get("warnings"):
                print(model, r.get("request_id"), r["warnings"])
            with wave.open(io.BytesIO(base64.b64decode(r["audios"][0]))) as clip:
                if i == 0:
                    joined.setparams(clip.getparams())
                joined.writeframes(clip.readframes(clip.getnframes()))
    return base64.b64encode(out.getvalue()).decode()

@app.get("/")
def home():
    return FileResponse("static/index.html")

@app.post("/api/scan")
def scan(file: UploadFile = File(...), lang: str = Form("hi-IN")):
    if lang not in VOICES:
        raise HTTPException(400, "Unsupported language.")
    data = file.file.read(5_000_001)
    if len(data) > 5_000_000:
        raise HTTPException(413, "Image is too large.")
    today = datetime.date.today()
    if used.get(today, 0) >= DAILY_LIMIT:
        raise HTTPException(429, "Today's demo limit is reached.")
    used[today] = used.get(today, 0) + 1

    res = extract("bill.jpg", data, "image/jpeg")
    summary = summarise(res.result)
    if lang != "en-IN":
        summary = post("translate", {
            "input": summary, "source_language_code": "en-IN",
            "target_language_code": lang, "model": "mayura:v1",
            "mode": "formal"})["translated_text"]
        clips = [{"model": m, "audio": speak(summary, lang, m)} for m in MODELS]
    random.shuffle(clips)
    return {"bill": res.result, "notes": res.annotations,
            "summary": summary, "clips": clips}

class Vote(BaseModel):
    model: str
    lang: str
    amount: bool
    date: bool
    names: bool

@app.post("/api/feedback")
def feedback(v: Vote):
    if v.model not in MODELS or v.lang not in VOICES:
        raise HTTPException(400, "Unknown model or language.")
    with LOG.open("a", encoding="utf-8") as f:
        f.write(v.model_dump_json() + "\n")
    return {"ok": True}

@app.get("/api/results")
def results():
    totals = {}
    lines = LOG.read_text(encoding="utf-8").splitlines() if LOG.exists() else []
    for v in map(json.loads, lines):
        t = totals.setdefault(f"{v['model']} {v['lang']}",
                              {"votes": 0, "amount": 0, "date": 0, "names": 0})
        t["votes"] += 1
        for k in ("amount", "date", "names"):
            t[k] += v[k]
    return totals