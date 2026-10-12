from datetime import date, datetime, timezone

from sqlalchemy import BigInteger, Date, DateTime, Float, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Client(Base):
    __tablename__ = "clients"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (UniqueConstraint("client_id", "dedupe_key", name="uq_txn_client_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    txn_date: Mapped[date] = mapped_column(Date, index=True)
    narration: Mapped[str] = mapped_column(String(500))
    amount_paise: Mapped[int] = mapped_column(BigInteger)  # signed: credit +, debit -
    balance_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    dedupe_key: Mapped[str] = mapped_column(String(64))

    account_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str | None] = mapped_column(String(10), nullable=True)  # rule | llm | human
    # uncategorized | auto_approved | needs_review | reviewed
    status: Mapped[str] = mapped_column(String(20), default="uncategorized", index=True)
    categorized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ClientRule(Base):
    """A per-client keyword rule learned from a human correction."""

    __tablename__ = "client_rules"
    __table_args__ = (UniqueConstraint("client_id", "keyword", name="uq_rule_client_keyword"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), index=True)
    keyword: Mapped[str] = mapped_column(String(80))
    account_code: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
