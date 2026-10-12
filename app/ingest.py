import csv
import hashlib
import io
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Transaction

ALIASES: dict[str, set[str]] = {
    "date": {"date", "txn date", "transaction date", "value date"},
    "narration": {"narration", "description", "particulars", "remarks"},
    "debit": {"debit", "withdrawal", "withdrawals", "dr"},
    "credit": {"credit", "deposit", "deposits", "cr"},
    "balance": {"balance", "closing balance"},
}
REQUIRED = ("date", "narration", "debit", "credit")
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d %b %Y")


class StatementError(Exception):
    """The whole file is unusable (missing columns, too many rows)."""


@dataclass
class ParsedRow:
    txn_date: date
    narration: str
    amount_paise: int
    balance_paise: int | None


@dataclass
class ParseResult:
    rows: list[ParsedRow] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)


def _norm(header: str) -> str:
    return " ".join(header.strip().lower().split())


def _map_headers(fieldnames: list[str] | None) -> dict[str, str]:
    found: dict[str, str] = {}
    for raw in fieldnames or []:
        n = _norm(raw)
        for canon, names in ALIASES.items():
            if n in names and canon not in found:
                found[canon] = raw
    missing = [c for c in REQUIRED if c not in found]
    if missing:
        raise StatementError(f"Missing columns: {', '.join(missing)}")
    return found


def _paise(value: str | None, allow_negative: bool = False) -> int | None:
    v = (value or "").strip().replace(",", "")
    if v in ("", "-"):
        return None
    try:
        d = Decimal(v)
    except InvalidOperation:
        raise ValueError(f"invalid amount '{value}'")
    if not d.is_finite():
        raise ValueError(f"invalid amount '{value}'")
    if d < 0 and not allow_negative:
        raise ValueError("debit and credit amounts must not be negative")
    paise = d * 100
    if paise != paise.to_integral_value():
        raise ValueError("more than 2 decimal places")
    return int(paise)


def _parse_date(value: str | None) -> date:
    v = (value or "").strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognised date '{value}'")


def parse_statement(text: str, max_rows: int) -> ParseResult:
    reader = csv.DictReader(io.StringIO(text))
    cols = _map_headers(reader.fieldnames)
    result = ParseResult()
    seen = 0
    for line_no, row in enumerate(reader, start=2):
        if not any((v or "").strip() for v in row.values() if isinstance(v, str)):
            continue  # blank line
        seen += 1
        if seen > max_rows:
            raise StatementError(f"File has more than {max_rows} rows")
        try:
            narration = (row.get(cols["narration"]) or "").strip()[:500]
            if not narration:
                raise ValueError("empty narration")
            debit = _paise(row.get(cols["debit"]))
            credit = _paise(row.get(cols["credit"]))
            if debit is not None and credit is not None:
                raise ValueError("both debit and credit are filled")
            if debit is None and credit is None:
                raise ValueError("neither debit nor credit is filled")
            amount = credit if credit is not None else -debit  # type: ignore[operator]
            if amount == 0:
                raise ValueError("zero amount")
            balance = (
                _paise(row.get(cols["balance"]), allow_negative=True) if "balance" in cols else None
            )
            result.rows.append(
                ParsedRow(_parse_date(row.get(cols["date"])), narration, amount, balance)
            )
        except ValueError as e:
            result.errors.append({"row": line_no, "error": str(e)})
    return result


def dedupe_keys(rows: list[ParsedRow]) -> list[str]:
    """Stable per-row keys. Identical rows in one file get distinct keys via an occurrence
    counter, so re-uploading the same file is idempotent but real repeats are kept."""
    seen: dict[tuple, int] = {}
    keys: list[str] = []
    for r in rows:
        base = (r.txn_date.isoformat(), r.narration, r.amount_paise, r.balance_paise)
        n = seen.get(base, 0)
        seen[base] = n + 1
        keys.append(hashlib.sha256(repr(base + (n,)).encode()).hexdigest())
    return keys


def store_rows(db: Session, client_id: int, rows: list[ParsedRow]) -> tuple[int, int]:
    if not rows:
        return 0, 0
    keys = dedupe_keys(rows)
    existing = set(
        db.scalars(
            select(Transaction.dedupe_key).where(
                Transaction.client_id == client_id, Transaction.dedupe_key.in_(keys)
            )
        ).all()
    )
    new = [(r, k) for r, k in zip(rows, keys) if k not in existing]
    db.add_all(
        Transaction(
            client_id=client_id,
            txn_date=r.txn_date,
            narration=r.narration,
            amount_paise=r.amount_paise,
            balance_paise=r.balance_paise,
            dedupe_key=k,
        )
        for r, k in new
    )
    db.commit()
    return len(new), len(rows) - len(new)
