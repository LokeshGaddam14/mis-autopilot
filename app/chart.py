from dataclasses import dataclass


@dataclass(frozen=True)
class Account:
    code: str
    name: str
    kind: str  # income | expense | financing | transfer


CHART: tuple[Account, ...] = (
    Account("REV_SUBSCRIPTION", "Revenue - subscriptions", "income"),
    Account("REV_OTHER", "Revenue - other", "income"),
    Account("EXP_SALARIES", "Salaries and wages", "expense"),
    Account("EXP_CLOUD", "Cloud and hosting", "expense"),
    Account("EXP_SOFTWARE", "Software subscriptions", "expense"),
    Account("EXP_MARKETING", "Marketing and advertising", "expense"),
    Account("EXP_RENT", "Rent and workspace", "expense"),
    Account("EXP_PROFESSIONAL", "Professional and consulting fees", "expense"),
    Account("EXP_TRAVEL", "Travel and conveyance", "expense"),
    Account("EXP_STATUTORY", "Statutory dues paid (GST, TDS, PF)", "expense"),
    Account("EXP_BANK_CHARGES", "Bank charges", "expense"),
    Account("EXP_OTHER", "Other operating expenses", "expense"),
    Account("FIN_EQUITY", "Equity funding received", "financing"),
    Account("INTERNAL_TRANSFER", "Transfer between own accounts", "transfer"),
)
BY_CODE: dict[str, Account] = {a.code: a for a in CHART}
CODES: frozenset[str] = frozenset(BY_CODE)


def sign_ok(code: str, amount_paise: int) -> bool:
    """Income must be money in, expenses must be money out. Others may go either way."""
    kind = BY_CODE[code].kind
    if kind == "income":
        return amount_paise > 0
    if kind == "expense":
        return amount_paise < 0
    return True
