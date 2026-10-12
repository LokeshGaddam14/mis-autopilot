from datetime import date

import pytest

from app.ingest import StatementError, dedupe_keys, parse_statement

GOOD = """Date,Narration,Debit,Credit,Balance
01-07-2026,NEFT-SALARY JUL26-EMP01,150000.00,,2350000.00
02-07-2026,RAZORPAY SETTLEMENT SETL1,,45000.50,2395000.50
03-07-2026,AWS INDIA 8822,"60,250.25",,2334750.25
"""


def upload(client, cid, text):
    return client.post(
        f"/clients/{cid}/statements", files={"file": ("s.csv", text.encode(), "text/csv")}
    )


def test_parse_ok():
    r = parse_statement(GOOD, 100)
    assert not r.errors
    assert [x.amount_paise for x in r.rows] == [-15000000, 4500050, -6025025]
    assert r.rows[0].txn_date == date(2026, 7, 1)
    assert r.rows[0].balance_paise == 235000000


def test_alias_headers_and_optional_balance():
    r = parse_statement("Txn Date,Description,Withdrawal,Deposit\n2026-07-01,Test payment,100.00,\n", 10)
    assert r.rows[0].amount_paise == -10000 and r.rows[0].balance_paise is None


def test_missing_column_rejects_file():
    with pytest.raises(StatementError):
        parse_statement("Date,Narration,Amount\n01-07-2026,x,10\n", 10)


def test_too_many_rows_rejects_file():
    with pytest.raises(StatementError):
        parse_statement(GOOD, 2)


def test_bad_rows_are_reported_not_fatal():
    text = (
        "Date,Narration,Debit,Credit\n"
        "01-07-2026,both set,10.00,10.00\n"
        "not-a-date,bad date,10.00,\n"
        "01-07-2026,neither,,\n"
        "01-07-2026,negative,-5.00,\n"
        "01-07-2026,zero,0.00,\n"
        "01-07-2026,nan,NaN,\n"
        "01-07-2026,ok row,10.00,\n"
    )
    r = parse_statement(text, 100)
    assert len(r.rows) == 1 and len(r.errors) == 6
    assert r.errors[0]["row"] == 2


def test_dedupe_keys_keep_real_repeats_and_are_stable():
    text = "Date,Narration,Debit,Credit\n01-07-2026,UBER,100.00,\n01-07-2026,UBER,100.00,\n"
    keys = dedupe_keys(parse_statement(text, 10).rows)
    assert len(set(keys)) == 2
    assert dedupe_keys(parse_statement(text, 10).rows) == keys


def test_upload_is_idempotent(client):
    cid = client.post("/clients", json={"name": "Acme"}).json()["id"]
    assert upload(client, cid, GOOD).json()["inserted"] == 3
    again = upload(client, cid, GOOD).json()
    assert again["inserted"] == 0 and again["duplicates"] == 3
    rows = client.get(f"/clients/{cid}/transactions").json()
    assert len(rows) == 3 and rows[0]["amount_inr"] == "-150000.00"


def test_upload_error_paths(client):
    cid = client.post("/clients", json={"name": "Acme"}).json()["id"]
    assert upload(client, cid, "Date,Narration,Amount\n").status_code == 422
    assert upload(client, 999, GOOD).status_code == 404
    bad = client.post(
        f"/clients/{cid}/statements", files={"file": ("s.csv", b"\xff\xfe\x00bad", "text/csv")}
    )
    assert bad.status_code == 400
    assert client.post("/clients", json={"name": "Acme"}).status_code == 409
