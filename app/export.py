from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.chart import BY_CODE
from app.models import Transaction
from app.reports import NOTES, JournalLine, MISReport, expense_codes

MONEY = "#,##0.00;[Red]-#,##0.00"
PCT = '0.0"%"'
BOLD = Font(bold=True)
HEAD_FILL = PatternFill("solid", start_color="DDE3EA")


def _rupees(paise: int | None) -> float | None:
    return None if paise is None else float(Decimal(paise) / 100)


def _header(ws, row: int, values: list[str]) -> None:
    for i, v in enumerate(values, start=1):
        c = ws.cell(row=row, column=i, value=v)
        c.font, c.fill = BOLD, HEAD_FILL
        c.alignment = Alignment(horizontal="left" if i == 1 else "right")


def _widths(ws, widths: list[int]) -> None:
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def _mis_sheet(ws, client_name: str, report: MISReport) -> None:
    ws.title = "MIS"
    ws["A1"] = f"Monthly MIS - {client_name}"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = "Amounts in INR. Built from the bank statement; only approved lines are included."
    months = [m.month for m in report.months]
    _header(ws, 4, ["Line item"] + months)
    r = 5

    def row(label: str, values: list, fmt: str | None = MONEY, bold: bool = False) -> None:
        nonlocal r
        ws.cell(row=r, column=1, value=label).font = BOLD if bold else Font()
        for i, v in enumerate(values, start=2):
            c = ws.cell(row=r, column=i, value=v)
            if fmt and v is not None:
                c.number_format = fmt
            if bold:
                c.font = BOLD
        r += 1

    row("Revenue", [_rupees(m.revenue) for m in report.months], bold=True)
    ws.cell(row=r, column=1, value="Expenses").font = BOLD
    r += 1
    for code in expense_codes(report):
        row(f"  {BY_CODE[code].name}", [_rupees(m.expenses.get(code, 0)) for m in report.months])
    row("Total expenses", [_rupees(m.total_expenses) for m in report.months], bold=True)
    row("Net burn (expenses - revenue)", [_rupees(m.net_burn) for m in report.months], bold=True)
    row("Equity funding received", [_rupees(m.financing) for m in report.months])
    row("Closing bank balance", [_rupees(m.closing_balance) for m in report.months], bold=True)
    row("Revenue change vs prior month (%)", [m.revenue_mom_pct for m in report.months], fmt=PCT)
    row("Expense change vs prior month (%)", [m.expenses_mom_pct for m in report.months], fmt=PCT)
    row("Unresolved lines (count)", [m.unresolved_count for m in report.months], fmt="0")
    row("Unresolved lines (amount)", [_rupees(m.unresolved_amount) for m in report.months])

    r += 1
    ws.cell(row=r, column=1, value="Summary").font = BOLD
    r += 1
    for label, value, fmt in [
        ("Latest bank balance", _rupees(report.closing_balance), MONEY),
        ("Average net burn (last 3 months)", _rupees(round(report.avg_net_burn)) if report.avg_net_burn is not None else None, MONEY),
        ("Runway (months)", report.runway_months if report.runway_months is not None else "n/a (not burning cash)", "0.0"),
    ]:
        ws.cell(row=r, column=1, value=label)
        c = ws.cell(row=r, column=2, value=value)
        if isinstance(value, (int, float)):
            c.number_format = fmt
        r += 1
    r += 1
    for note in NOTES:
        ws.cell(row=r, column=1, value=note).font = Font(italic=True)
        r += 1
    _widths(ws, [44] + [16] * max(len(months), 1))
    ws.freeze_panes = "B5"


def _journal_sheet(ws, journal: list[JournalLine]) -> None:
    ws.title = "Journal Entries"
    _header(ws, 1, ["Date", "Narration", "Account code", "Account", "Debit", "Credit", "Txn ID"])
    for i, j in enumerate(journal, start=2):
        ws.cell(row=i, column=1, value=j.txn_date).number_format = "DD-MM-YYYY"
        ws.cell(row=i, column=2, value=j.narration)
        ws.cell(row=i, column=3, value=j.account_code)
        ws.cell(row=i, column=4, value=j.account_name)
        ws.cell(row=i, column=5, value=_rupees(j.debit_paise)).number_format = MONEY
        ws.cell(row=i, column=6, value=_rupees(j.credit_paise)).number_format = MONEY
        ws.cell(row=i, column=7, value=j.txn_id)
    total_row = len(journal) + 2
    debit = sum(j.debit_paise for j in journal)
    credit = sum(j.credit_paise for j in journal)
    ws.cell(row=total_row, column=4, value="TOTAL").font = BOLD
    ws.cell(row=total_row, column=5, value=_rupees(debit)).number_format = MONEY
    ws.cell(row=total_row, column=6, value=_rupees(credit)).number_format = MONEY
    ws.cell(row=total_row + 1, column=4, value="Debits equal credits?").font = BOLD
    ws.cell(row=total_row + 1, column=5, value="YES" if debit == credit else "NO")
    _widths(ws, [12, 44, 20, 36, 16, 16, 9])
    ws.freeze_panes = "A2"


def _review_sheet(ws, rows: list[Transaction]) -> None:
    ws.title = "Needs Review"
    _header(ws, 1, ["Date", "Narration", "Amount", "Suggested account", "Confidence", "Status"])
    for i, t in enumerate(rows, start=2):
        ws.cell(row=i, column=1, value=t.txn_date).number_format = "DD-MM-YYYY"
        ws.cell(row=i, column=2, value=t.narration)
        ws.cell(row=i, column=3, value=_rupees(t.amount_paise)).number_format = MONEY
        ws.cell(row=i, column=4, value=t.account_code or "(none)")
        ws.cell(row=i, column=5, value=t.confidence)
        ws.cell(row=i, column=6, value=t.status)
    _widths(ws, [12, 44, 16, 24, 12, 16])
    ws.freeze_panes = "A2"


def build_workbook(
    client_name: str, report: MISReport, journal: list[JournalLine], unresolved: list[Transaction]
) -> bytes:
    wb = Workbook()
    _mis_sheet(wb.active, client_name, report)
    _journal_sheet(wb.create_sheet(), journal)
    _review_sheet(wb.create_sheet(), unresolved)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
