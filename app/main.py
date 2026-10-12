import re
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models  # noqa: F401  (registers tables)
from app.categorizer import categorize_pending
from app.chart import CHART
from app.config import settings
from app.db import Base, engine, get_db
from app.export import build_workbook
from app.ingest import StatementError, parse_statement, store_rows
from app.llm import LLMError
from app.models import Client, Transaction
from app.reports import (
    APPROVED,
    client_transactions,
    compute_mis,
    inr,
    journal_entries,
    mis_to_dict,
)
from app.review import ReviewConflict, ReviewError, apply_review
from app.security import require_api_key

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    yield


app = FastAPI(
    title="MIS Autopilot",
    version="1.0.0",
    description=(
        "Turns a startup's bank statement into categorized journal entries and a monthly MIS pack. "
        "Rules first, LLM for the rest, a human for anything uncertain."
    ),
    lifespan=lifespan,
)
api = APIRouter(dependencies=[Depends(require_api_key)])


# ------------------------------------------------------------------ schemas
class ClientIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class ClientOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class TransactionOut(BaseModel):
    id: int
    txn_date: date
    narration: str
    amount_inr: str
    account_code: str | None
    confidence: float | None
    source: str | None
    status: str


class ReviewIn(BaseModel):
    account_code: str = Field(min_length=1, max_length=40)
    save_rule: bool = False
    rule_keyword: str | None = Field(default=None, max_length=80)


def to_out(t: Transaction) -> TransactionOut:
    return TransactionOut(
        id=t.id,
        txn_date=t.txn_date,
        narration=t.narration,
        amount_inr=inr(t.amount_paise),
        account_code=t.account_code,
        confidence=t.confidence,
        source=t.source,
        status=t.status,
    )


def client_or_404(db: Session, client_id: int) -> Client:
    client = db.get(Client, client_id)
    if not client:
        raise HTTPException(404, "Client not found")
    return client


# ------------------------------------------------------------------- public
@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# ---------------------------------------------------------------- protected
@api.get("/chart")
def chart() -> list[dict[str, str]]:
    return [{"code": a.code, "name": a.name, "kind": a.kind} for a in CHART]


@api.post("/clients", response_model=ClientOut, status_code=201)
def create_client(body: ClientIn, db: Session = Depends(get_db)) -> Client:
    client = Client(name=body.name.strip())
    db.add(client)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Client already exists")
    return client


@api.get("/clients", response_model=list[ClientOut])
def list_clients(db: Session = Depends(get_db)):
    return db.scalars(select(Client).order_by(Client.name)).all()


@api.post("/clients/{client_id}/statements")
def upload_statement(
    client_id: int, file: UploadFile = File(...), db: Session = Depends(get_db)
) -> dict:
    client_or_404(db, client_id)
    data = file.file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(413, "File too large")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(400, "File must be a UTF-8 CSV")
    try:
        result = parse_statement(text, settings.max_rows)
    except StatementError as e:
        raise HTTPException(422, str(e))
    inserted, duplicates = store_rows(db, client_id, result.rows)
    return {
        "inserted": inserted,
        "duplicates": duplicates,
        "rejected_rows": len(result.errors),
        "errors": result.errors[:20],
    }


@api.post("/clients/{client_id}/categorize")
def categorize(client_id: int, limit: int = 25, db: Session = Depends(get_db)) -> dict[str, int]:
    client_or_404(db, client_id)
    try:
        return categorize_pending(db, client_id, limit=max(1, min(limit, 50)))
    except LLMError as e:
        raise HTTPException(502, f"LLM provider error: {e}")


@api.get("/clients/{client_id}/transactions", response_model=list[TransactionOut])
def list_transactions(
    client_id: int,
    status: str | None = None,
    limit: int = 200,
    db: Session = Depends(get_db),
):
    client_or_404(db, client_id)
    q = (
        select(Transaction)
        .where(Transaction.client_id == client_id)
        .order_by(Transaction.txn_date, Transaction.id)
        .limit(max(1, min(limit, 1000)))
    )
    if status:
        q = q.where(Transaction.status == status)
    return [to_out(t) for t in db.scalars(q).all()]


@api.get("/clients/{client_id}/status")
def status_counts(client_id: int, db: Session = Depends(get_db)) -> dict[str, int]:
    client_or_404(db, client_id)
    rows = db.execute(
        select(Transaction.status, func.count())
        .where(Transaction.client_id == client_id)
        .group_by(Transaction.status)
    ).all()
    counts = {status: n for status, n in rows}
    counts["total"] = sum(counts.values())
    return counts


@api.post("/transactions/{txn_id}/review")
def review_transaction(txn_id: int, body: ReviewIn, db: Session = Depends(get_db)) -> dict:
    txn = db.get(Transaction, txn_id)
    if not txn:
        raise HTTPException(404, "Transaction not found")
    try:
        keyword, applied = apply_review(db, txn, body.account_code, body.save_rule, body.rule_keyword)
    except ReviewConflict as e:
        raise HTTPException(409, str(e))
    except ReviewError as e:
        raise HTTPException(422, str(e))
    return {"transaction": to_out(txn), "rule_saved": keyword, "other_lines_resolved": applied}


@api.get("/clients/{client_id}/journal")
def journal(client_id: int, db: Session = Depends(get_db)) -> dict:
    client_or_404(db, client_id)
    lines = journal_entries(client_transactions(db, client_id))
    return {
        "lines": [
            {
                "txn_id": j.txn_id,
                "date": j.txn_date.isoformat(),
                "narration": j.narration,
                "account_code": j.account_code,
                "account": j.account_name,
                "debit": inr(j.debit_paise),
                "credit": inr(j.credit_paise),
            }
            for j in lines
        ],
        "total_debit": inr(sum(j.debit_paise for j in lines)),
        "total_credit": inr(sum(j.credit_paise for j in lines)),
    }


@api.get("/clients/{client_id}/mis")
def mis(client_id: int, db: Session = Depends(get_db)) -> dict:
    client = client_or_404(db, client_id)
    return mis_to_dict(compute_mis(client_transactions(db, client_id)), client.name)


@api.get("/clients/{client_id}/export.xlsx")
def export_xlsx(client_id: int, db: Session = Depends(get_db)) -> Response:
    client = client_or_404(db, client_id)
    txns = client_transactions(db, client_id)
    content = build_workbook(
        client.name,
        compute_mis(txns),
        journal_entries(txns),
        [t for t in txns if t.status not in APPROVED],
    )
    filename = re.sub(r"[^A-Za-z0-9_-]+", "_", client.name).strip("_") or "client"
    return Response(
        content=content,
        media_type=XLSX,
        headers={"Content-Disposition": f'attachment; filename="mis_{filename}.xlsx"'},
    )


app.include_router(api)
