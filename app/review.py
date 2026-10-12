import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.categorizer import _kw_regex, client_rule_match
from app.chart import CODES, sign_ok
from app.models import ClientRule, Transaction

GENERIC_TOKENS = {
    "NEFT", "IMPS", "UPI", "RTGS", "INV", "PAYMENT", "TRF", "REF", "INWARD", "OUTWARD",
}


class ReviewError(ValueError):
    """Invalid review request (HTTP 422)."""


class ReviewConflict(Exception):
    """Transaction is not in a reviewable state (HTTP 409)."""


def normalize_keyword(raw: str) -> str:
    return " ".join(re.findall(r"[A-Z0-9]+", raw.upper()))


def default_keyword(narration: str) -> str | None:
    """First two meaningful words of the narration, e.g. 'UPI-RAHUL TRADERS-PAYMENT' -> 'RAHUL TRADERS'."""
    tokens = [
        t for t in re.findall(r"[A-Z]+", narration.upper()) if len(t) >= 3 and t not in GENERIC_TOKENS
    ]
    return " ".join(tokens[:2]) or None


def apply_review(
    db: Session,
    txn: Transaction,
    account_code: str,
    save_rule: bool = False,
    rule_keyword: str | None = None,
) -> tuple[str | None, int]:
    """Human decision on one line. Returns (saved_rule_keyword, other_lines_resolved_by_it)."""
    if txn.status == "uncategorized":
        raise ReviewConflict("Transaction has not been categorized yet")
    code = (account_code or "").strip().upper()
    if code not in CODES:
        raise ReviewError(f"Unknown account code '{account_code}'")
    if not sign_ok(code, txn.amount_paise):
        raise ReviewError("Account direction does not match the transaction (money in vs out)")

    keyword: str | None = None
    if save_rule:
        keyword = normalize_keyword(rule_keyword) if rule_keyword else default_keyword(txn.narration)
        if not keyword or len(keyword) < 3 or len(keyword) > 80:
            raise ReviewError("Could not derive a rule keyword; supply rule_keyword (3-80 chars)")
        if not _kw_regex(keyword).search(txn.narration.upper()):
            raise ReviewError("rule_keyword must appear in the narration")

    txn.account_code, txn.confidence, txn.source = code, 1.0, "human"
    txn.status, txn.categorized_at = "reviewed", datetime.now(timezone.utc)

    applied = 0
    if keyword:
        rule = db.scalar(
            select(ClientRule).where(
                ClientRule.client_id == txn.client_id, ClientRule.keyword == keyword
            )
        )
        if rule:
            rule.account_code = code
        else:
            db.add(ClientRule(client_id=txn.client_id, keyword=keyword, account_code=code))
        db.flush()
        rules = [
            (r.keyword, r.account_code)
            for r in db.scalars(select(ClientRule).where(ClientRule.client_id == txn.client_id)).all()
        ]
        siblings = db.scalars(
            select(Transaction).where(
                Transaction.client_id == txn.client_id,
                Transaction.status == "needs_review",
                Transaction.id != txn.id,
            )
        ).all()
        for s in siblings:
            matched = client_rule_match(s.narration, rules)
            if matched and sign_ok(matched, s.amount_paise):
                s.account_code, s.confidence, s.source = matched, 1.0, "rule"
                s.status, s.categorized_at = "auto_approved", datetime.now(timezone.utc)
                applied += 1
    db.commit()
    return keyword, applied
