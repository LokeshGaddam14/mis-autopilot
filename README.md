# MIS Autopilot

Turns a startup's raw bank statement into categorized **journal entries** and a **monthly MIS pack** (revenue, expense breakdown, net burn, runway, month-on-month change) as an Excel file.

Built around one rule from finance work: **a silent wrong number is worse than a flagged one.** Rules categorize what they can, an LLM handles the rest, and anything uncertain goes to a human review queue. The MIS only counts approved lines and reports the unresolved ones separately.

> All data in this repo is synthetic (a fictional SaaS startup). Never put real client data in it.

## How it works

```
CSV bank statement
      |
      v
 ingest ----------> validate columns, parse INR to integer paise, dedupe (idempotent re-upload)
      |
      v
 categorize
   1. client rules   (learned from human corrections)      -> source "rule",  confidence 1.0
   2. global rules   (keywords, word-boundary, one match)  -> source "rule",  confidence 0.99
   3. LLM (Groq)     (only if no rule matched)             -> source "llm",   confidence from model
      |
      +-- direction check: income must be money in, expenses money out
      +-- confidence >= 0.9 and direction ok  -> auto_approved
      +-- otherwise                           -> needs_review
      v
 review queue ----> human picks an account; optionally saves a keyword rule,
      |             which resolves matching pending lines and future statements
      v
 reports ---------> double-entry journal, monthly MIS, Excel export (MIS / Journal / Needs Review)
```

## Design decisions

- **Money is integer paise**, never floats. Excel output converts at the edge.
- **Rules before the LLM.** Cheap, deterministic, explainable. On the sample statement rules cover 81 of 103 lines; the LLM only sees the other 22. Rule-decidable lines are processed first, so an LLM outage never blocks them.
- **Direction check.** A line the model calls "revenue" but that is money out is never auto-approved. Human corrections are validated the same way.
- **Strict model output.** JSON is validated against the chart of accounts. Invalid output is retried with backoff; transient errors (429, 5xx, garbled JSON) and permanent errors (bad key) are handled differently.
- **Untrusted text.** Bank narrations are controlled by counterparties, so they are sanitized and wrapped as data in the prompt.
- **Idempotent upload.** Re-uploading a statement inserts nothing; genuinely repeated identical lines in one file are kept.
- **MIS never guesses.** Unresolved lines are excluded and counted per month, with their total amount.
- **Auth.** Set `APP_API_KEY` and every endpoint except `/health` requires an `X-API-Key` header. Unset means open (local development only).

## Chart of accounts

Revenue (subscriptions, other); expenses (salaries, cloud, software, marketing, rent, professional fees, travel, statutory dues, bank charges, other); equity funding; transfers between own accounts (excluded from burn). See `GET /chart` or `app/chart.py`.

## Run locally

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows. On macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
copy .env.example .env            # then add your GROQ_API_KEY
python scripts/generate_data.py   # regenerates the synthetic statement
pytest -q
uvicorn app.main:app --reload     # interactive docs at http://localhost:8000/docs
```

End-to-end smoke test against a running instance (local or deployed):

```bash
BASE_URL=http://localhost:8000 python scripts/demo.py
```

### Typical flow

1. `POST /clients` creates a client.
2. `POST /clients/{id}/statements` uploads a CSV (`Date, Narration, Debit, Credit[, Balance]`; common header aliases accepted).
3. `POST /clients/{id}/categorize` runs rules and the LLM (repeat until `remaining` is 0).
4. `GET /clients/{id}/transactions?status=needs_review` lists lines for a human.
5. `POST /transactions/{id}/review` with `{"account_code": "EXP_TRAVEL", "save_rule": true}`.
6. `GET /clients/{id}/mis`, `/journal`, or `/export.xlsx`.

## Sample output

`sample_data/sample_mis_output.xlsx` is produced by `python scripts/build_sample_output.py` with **no LLM calls**: rules approve 81 lines, the 22 ambiguous lines land in the review queue, and a scripted reviewer resolves them through the real review API (7 decisions; the saved rules resolve the other 15 automatically). Result for Jul-Sep 2026: revenue growing from ₹6.75 lakh to ₹10.36 lakh a month, expenses flat at about ₹10 lakh, 0 unresolved lines, journal debits equal credits.

## Deploy (Render + Supabase)

1. Create a Supabase project and copy its Postgres connection string (use the session or direct connection).
2. Push this repo to GitHub, then on Render choose **New > Blueprint** and select the repo (`render.yaml` is included).
3. Set `DATABASE_URL` (the Supabase string; `postgres://` and `postgresql://` are both accepted) and `GROQ_API_KEY`. Render generates `APP_API_KEY`; copy it from the dashboard.
4. Verify: `BASE_URL=https://<your-app>.onrender.com APP_API_KEY=<key> python scripts/demo.py`.

The free Render plan sleeps when idle, so the first request after a pause is slow.

## Limitations (deliberate scope)

- Single-tenant. A shared API key, no user accounts or per-client isolation.
- Tables are created on startup; there are no migrations yet (Alembic is the next step).
- CSV and INR only. No PDF statements, no Tally or Zoho integration, no multi-currency.
- LLM self-reported confidence is not well calibrated, so the auto-approve threshold is strict (0.9) and rules do most of the work. Accuracy has not been measured on real data.
- CI mocks the LLM. The Groq call itself is exercised only manually.
- Runway ignores cash held in other accounts and is only as complete as the approved lines.

## Layout

```
app/
  main.py         API endpoints
  ingest.py       CSV parsing, validation, dedupe
  categorizer.py  rules + LLM pipeline, direction check
  review.py       human review and learned rules
  reports.py      journal entries and MIS calculations
  export.py       Excel workbook
  llm.py          Groq client
  chart.py        chart of accounts
scripts/          data generator, sample builder, smoke test
tests/            35 tests (ingest, categorizer, review, reports, export, auth)
```

Built with AI-assisted development (Claude).
