"""Smoke-test a running instance (local or deployed) with the synthetic statement.

    BASE_URL=https://your-app.onrender.com APP_API_KEY=... python scripts/demo.py
"""
import os
import sys
import time
from pathlib import Path

import httpx

CSV = Path(__file__).resolve().parent.parent / "sample_data" / "acme_labs_jul_sep_2026.csv"


def main() -> int:
    base = os.environ.get("BASE_URL", "http://localhost:8000").rstrip("/")
    headers = {"X-API-Key": os.environ["APP_API_KEY"]} if os.environ.get("APP_API_KEY") else {}
    with httpx.Client(base_url=base, headers=headers, timeout=120) as c:
        c.get("/health").raise_for_status()
        cid = c.post("/clients", json={"name": f"Demo {int(time.time())}"}).raise_for_status().json()["id"]
        with CSV.open("rb") as f:
            up = c.post(f"/clients/{cid}/statements", files={"file": (CSV.name, f, "text/csv")})
        print("upload:", up.raise_for_status().json())
        for _ in range(10):
            res = c.post(f"/clients/{cid}/categorize", params={"limit": 50})
            if res.status_code == 502:
                print("LLM unavailable:", res.json()["detail"])
                break
            stats = res.raise_for_status().json()
            print("categorize:", stats)
            if stats["remaining"] == 0 or stats["rules"] + stats["llm"] == 0:
                break
        print("status:", c.get(f"/clients/{cid}/status").json())
        summary = c.get(f"/clients/{cid}/mis").json()["summary"]
        print("summary:", {k: v for k, v in summary.items() if k != "notes"})
        out = Path("mis_demo.xlsx")
        out.write_bytes(c.get(f"/clients/{cid}/export.xlsx").content)
        print("saved", out.resolve())
    return 0


if __name__ == "__main__":
    sys.exit(main())
