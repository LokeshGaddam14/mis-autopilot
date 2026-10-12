"""Build sample_data/sample_mis_output.xlsx end to end, with no LLM calls.

Rules categorize what they can; the LLM is replaced by a stub that answers UNSURE, so the
ambiguous lines land in the review queue exactly as they would for a real low-confidence
answer. A scripted 'reviewer' then resolves them through the real review API.
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
tmp = Path(tempfile.mkdtemp()) / "sample.db"
os.environ["DATABASE_URL"] = f"sqlite:///{tmp}"
os.environ["APP_API_KEY"] = ""
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.categorizer import categorize_pending  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402

CSV = ROOT / "sample_data" / "acme_labs_jul_sep_2026.csv"
OUT = ROOT / "sample_data" / "sample_mis_output.xlsx"

# What a human reviewer would decide for the lines no rule can classify.
REVIEWER = {
    "UBER INDIA": "EXP_TRAVEL",
    "MAKEMYTRIP": "EXP_TRAVEL",
    "PROF FEES": "EXP_PROFESSIONAL",
    "ZENITH CONSULTING": "EXP_PROFESSIONAL",
    "RAHUL TRADERS": "EXP_OTHER",
    "VENDOR ABC": "EXP_OTHER",
    "UNKNOWN": "REV_OTHER",
}


def llm_unsure(system: str, user: str) -> str:
    return '{"account_code": "UNSURE", "confidence": 0.0}'


with TestClient(app) as c:
    cid = c.post("/clients", json={"name": "Acme Labs (synthetic)"}).json()["id"]
    with CSV.open("rb") as f:
        print("upload      :", c.post(f"/clients/{cid}/statements", files={"file": (CSV.name, f, "text/csv")}).json())
    with SessionLocal() as db:
        print("categorize  :", categorize_pending(db, cid, limit=500, llm=llm_unsure, sleep=lambda _s: None))
    print("status      :", c.get(f"/clients/{cid}/status").json())
    before = c.get(f"/clients/{cid}/mis").json()["summary"]
    print("MIS before review -> unresolved lines:", before["unresolved_lines"])

    resolved_by_rule = 0
    for t in c.get(f"/clients/{cid}/transactions", params={"status": "needs_review"}).json():
        current = c.get(f"/clients/{cid}/transactions", params={"status": "needs_review"}).json()
        if t["id"] not in {x["id"] for x in current}:
            continue  # already resolved by a rule saved earlier in this loop
        code = next((v for k, v in REVIEWER.items() if k in t["narration"].upper()), None)
        if code is None:
            continue
        r = c.post(f"/transactions/{t['id']}/review", json={"account_code": code, "save_rule": True})
        if r.status_code != 200:
            print("review failed:", t["narration"], r.json())
            continue
        resolved_by_rule += r.json()["other_lines_resolved"]
    print("lines resolved automatically by saved rules:", resolved_by_rule)
    print("status      :", c.get(f"/clients/{cid}/status").json())

    mis = c.get(f"/clients/{cid}/mis").json()
    print("summary     :", {k: v for k, v in mis["summary"].items() if k != "notes"})
    OUT.write_bytes(c.get(f"/clients/{cid}/export.xlsx").content)
    print("wrote       :", OUT)
