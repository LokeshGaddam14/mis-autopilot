from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.chart import BY_CODE, CHART
from app.models import Transaction

APPROVED = ("auto_approved", "reviewed")
BANK_CODE, BANK_NAME = "BANK", "Bank"

NOTES = [
    "Only approved lines are included. Lines awaiting review are counted as unresolved, never guessed.",
    "Transfers between own accounts are excluded from revenue, expenses and burn.",
    "Runway = latest bank balance / average net burn of the last 3 months. It ignores cash held in other accounts.",
]


def inr(paise: int) -> str:
    return f"{Decimal(paise) / 100:.2f}"


def client_transactions(db: Session, client_id: int) -> list[Transaction]:
    return list(
        db.scalars(
            select(Transaction)
            .where(Transaction.client_id == client_id)
            .order_by(Transaction.txn_date, Transaction.id)
        ).all()
    )


# ---------------------------------------------------------------- journal entries
@dataclass(frozen=True)
class JournalLine:
    txn_id: int
    txn_date: date
    narration: str
    account_code: str
    account_name: str
    debit_paise: int
    credit_paise: int


def journal_entries(txns: list[Transaction]) -> list[JournalLine]:
    """Double entry per approved bank line. Money in: Dr Bank / Cr account. Money out: Dr account / Cr Bank."""
    lines: list[JournalLine] = []
    for t in txns:
        if t.status not in APPROVED or not t.account_code:
            continue
        acct = BY_CODE[t.account_code]
        amt = abs(t.amount_paise)
        bank = (t.id, t.txn_date, t.narration, BANK_CODE, BANK_NAME)
        other = (t.id, t.txn_date, t.narration, acct.code, acct.name)
        if t.amount_paise > 0:
            lines.append(JournalLine(*bank, amt, 0))
            lines.append(JournalLine(*other, 0, amt))
        else:
            lines.append(JournalLine(*other, amt, 0))
            lines.append(JournalLine(*bank, 0, amt))
    return lines


# ---------------------------------------------------------------------- MIS
@dataclass
class MonthMIS:
    month: str
    revenue: int = 0
    expenses: dict[str, int] = field(default_factory=dict)
    financing: int = 0
    closing_balance: int | None = None
    unresolved_count: int = 0
    unresolved_amount: int = 0
    revenue_mom_pct: float | None = None
    expenses_mom_pct: float | None = None

    @property
    def total_expenses(self) -> int:
        return sum(self.expenses.values())

    @property
    def net_burn(self) -> int:
        return self.total_expenses - self.revenue


@dataclass
class MISReport:
    months: list[MonthMIS]
    closing_balance: int | None
    avg_net_burn: float | None
    runway_months: float | None
    total_unresolved_count: int
    total_unresolved_amount: int


def _pct(cur: int, prev: int) -> float | None:
    return round((cur - prev) / prev * 100, 1) if prev > 0 else None


def compute_mis(txns: list[Transaction]) -> MISReport:
    months: dict[str, MonthMIS] = {}
    for t in sorted(txns, key=lambda t: (t.txn_date, t.id or 0)):
        key = f"{t.txn_date.year:04d}-{t.txn_date.month:02d}"
        m = months.setdefault(key, MonthMIS(month=key))
        if t.balance_paise is not None:
            m.closing_balance = t.balance_paise  # last line of the month wins
        if t.status in APPROVED and t.account_code:
            kind = BY_CODE[t.account_code].kind
            if kind == "income":
                m.revenue += t.amount_paise
            elif kind == "expense":
                m.expenses[t.account_code] = m.expenses.get(t.account_code, 0) - t.amount_paise
            elif kind == "financing":
                m.financing += t.amount_paise
            # transfers are intentionally excluded
        else:
            m.unresolved_count += 1
            m.unresolved_amount += abs(t.amount_paise)

    ordered = list(months.values())
    for prev, cur in zip(ordered, ordered[1:]):
        cur.revenue_mom_pct = _pct(cur.revenue, prev.revenue)
        cur.expenses_mom_pct = _pct(cur.total_expenses, prev.total_expenses)

    closing = next((m.closing_balance for m in reversed(ordered) if m.closing_balance is not None), None)
    recent = ordered[-3:]
    avg_burn = sum(m.net_burn for m in recent) / len(recent) if recent else None
    runway = None
    if avg_burn is not None and avg_burn > 0 and closing is not None and closing > 0:
        runway = round(closing / avg_burn, 1)
    return MISReport(
        months=ordered,
        closing_balance=closing,
        avg_net_burn=avg_burn,
        runway_months=runway,
        total_unresolved_count=sum(m.unresolved_count for m in ordered),
        total_unresolved_amount=sum(m.unresolved_amount for m in ordered),
    )


def expense_codes(report: MISReport) -> list[str]:
    used = {c for m in report.months for c in m.expenses}
    return [a.code for a in CHART if a.code in used]


def mis_to_dict(report: MISReport, client_name: str) -> dict:
    return {
        "client": client_name,
        "months": [
            {
                "month": m.month,
                "revenue": inr(m.revenue),
                "expenses": [
                    {"code": c, "name": BY_CODE[c].name, "amount": inr(m.expenses[c])}
                    for c in expense_codes(report)
                    if c in m.expenses
                ],
                "total_expenses": inr(m.total_expenses),
                "net_burn": inr(m.net_burn),
                "equity_funding": inr(m.financing),
                "closing_balance": inr(m.closing_balance) if m.closing_balance is not None else None,
                "revenue_mom_pct": m.revenue_mom_pct,
                "expenses_mom_pct": m.expenses_mom_pct,
                "unresolved_lines": m.unresolved_count,
                "unresolved_amount": inr(m.unresolved_amount),
            }
            for m in report.months
        ],
        "summary": {
            "closing_balance": inr(report.closing_balance) if report.closing_balance is not None else None,
            "avg_net_burn_last_3m": inr(round(report.avg_net_burn)) if report.avg_net_burn is not None else None,
            "runway_months": report.runway_months,
            "unresolved_lines": report.total_unresolved_count,
            "unresolved_amount": inr(report.total_unresolved_amount),
            "notes": NOTES,
        },
    }
