from datetime import date
from io import BytesIO

from openpyxl import load_workbook

from app.models import Transaction
from app.reports import compute_mis, journal_entries
from tests.helpers import seed


def txn(i, d, amount, code, status="auto_approved", balance=None):
    return Transaction(
        id=i, client_id=1, txn_date=d, narration=f"line {i}", amount_paise=amount,
        balance_paise=balance, dedupe_key=str(i), account_code=code, status=status,
    )


def sample():
    return [
        txn(1, date(2026, 7, 5), 10_000_000, "REV_SUBSCRIPTION"),
        txn(2, date(2026, 7, 10), -4_000_000, "EXP_CLOUD"),
        txn(3, date(2026, 7, 20), -1_000_000, "EXP_RENT"),
        txn(4, date(2026, 7, 25), -50_000, None, status="needs_review", balance=40_000_000),
        txn(5, date(2026, 8, 5), 12_000_000, "REV_SUBSCRIPTION"),
        txn(6, date(2026, 8, 10), -5_000_000, "EXP_CLOUD"),
        txn(7, date(2026, 8, 12), 7_500_000, "FIN_EQUITY"),
        txn(8, date(2026, 8, 20), -200_000, "INTERNAL_TRANSFER", balance=90_000_000),
    ]


def test_journal_is_balanced_and_directional():
    lines = journal_entries(sample())
    assert sum(j.debit_paise for j in lines) == sum(j.credit_paise for j in lines)
    assert len(lines) == 14  # 7 approved lines x 2; the unresolved one is excluded
    money_in = [j for j in lines if j.txn_id == 1]
    assert (money_in[0].account_code, money_in[0].debit_paise) == ("BANK", 10_000_000)
    assert (money_in[1].account_code, money_in[1].credit_paise) == ("REV_SUBSCRIPTION", 10_000_000)
    money_out = [j for j in lines if j.txn_id == 2]
    assert (money_out[0].account_code, money_out[0].debit_paise) == ("EXP_CLOUD", 4_000_000)
    assert (money_out[1].account_code, money_out[1].credit_paise) == ("BANK", 4_000_000)


def test_compute_mis_months():
    r = compute_mis(sample())
    jul, aug = r.months
    assert (jul.month, jul.revenue, jul.total_expenses, jul.net_burn) == ("2026-07", 10_000_000, 5_000_000, -5_000_000)
    assert jul.expenses == {"EXP_CLOUD": 4_000_000, "EXP_RENT": 1_000_000}
    assert (jul.unresolved_count, jul.unresolved_amount, jul.closing_balance) == (1, 50_000, 40_000_000)
    assert (aug.revenue, aug.total_expenses, aug.financing) == (12_000_000, 5_000_000, 7_500_000)
    assert aug.revenue_mom_pct == 20.0 and aug.expenses_mom_pct == 0.0
    assert aug.closing_balance == 90_000_000  # transfers are excluded from burn but not from the balance
    assert r.total_unresolved_count == 1 and r.runway_months is None  # profitable: no runway figure


def test_runway_when_burning_cash():
    r = compute_mis(
        [
            txn(1, date(2026, 7, 5), 1_000_000, "REV_SUBSCRIPTION"),
            txn(2, date(2026, 7, 6), -4_000_000, "EXP_CLOUD", balance=30_000_000),
        ]
    )
    assert r.months[0].net_burn == 3_000_000
    assert r.runway_months == 10.0


def test_mis_api_and_excel_export(db, client):
    c = seed(db, [("seed", -100)], name="Acme Labs (synthetic)")
    db.query(Transaction).delete()
    for t in sample():
        t.client_id = c.id
        t.id = None
        db.add(t)
    db.commit()

    body = client.get(f"/clients/{c.id}/mis").json()
    assert [m["month"] for m in body["months"]] == ["2026-07", "2026-08"]
    assert body["months"][0]["revenue"] == "100000.00"
    assert body["months"][0]["unresolved_lines"] == 1
    assert body["summary"]["unresolved_lines"] == 1 and body["summary"]["closing_balance"] == "900000.00"

    j = client.get(f"/clients/{c.id}/journal").json()
    assert j["total_debit"] == j["total_credit"]

    resp = client.get(f"/clients/{c.id}/export.xlsx")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert 'filename="mis_Acme_Labs_synthetic.xlsx"' in resp.headers["content-disposition"]

    wb = load_workbook(BytesIO(resp.content))
    assert wb.sheetnames == ["MIS", "Journal Entries", "Needs Review"]
    mis_cells = {row[0].value: [c.value for c in row[1:]] for row in wb["MIS"].iter_rows(min_row=5) if row[0].value}
    assert mis_cells["Revenue"][:2] == [100000.0, 120000.0]
    assert mis_cells["Net burn (expenses - revenue)"][:2] == [-50000.0, -70000.0]
    assert mis_cells["Unresolved lines (count)"][:2] == [1, 0]
    journal_ws = wb["Journal Entries"]
    last = journal_ws.max_row
    assert journal_ws.cell(row=last, column=5).value == "YES"
    assert journal_ws.cell(row=last - 1, column=5).value == journal_ws.cell(row=last - 1, column=6).value
    assert wb["Needs Review"].max_row == 2  # header + the one unresolved line
