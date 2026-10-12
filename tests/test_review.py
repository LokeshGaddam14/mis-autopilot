from app.categorizer import categorize_pending, client_rule_match
from app.models import ClientRule, Transaction
from app.review import default_keyword, normalize_keyword
from tests.helpers import boom, no_sleep, seed, unsure


def test_default_keyword_picks_meaningful_words():
    assert default_keyword("UPI-RAHUL TRADERS-PAYMENT") == "RAHUL TRADERS"
    assert default_keyword("IMPS-VENDOR ABC-INV 442") == "VENDOR ABC"
    assert default_keyword("NEFT-ZENITH CONSULTING-INV 17") == "ZENITH CONSULTING"
    assert default_keyword("UBER INDIA TECH") == "UBER INDIA"
    assert default_keyword("NEFT-12345") is None
    assert normalize_keyword(" rahul-traders ") == "RAHUL TRADERS"


def test_client_rule_conflict_is_ignored():
    rules = [("RAHUL", "EXP_OTHER"), ("TRADERS", "EXP_PROFESSIONAL")]
    assert client_rule_match("UPI-RAHUL TRADERS", rules) is None
    assert client_rule_match("UPI-RAHUL KUMAR", rules) == "EXP_OTHER"
    assert client_rule_match("SOMETHING ELSE", rules) is None


def test_review_validates_and_records_human_decision(db, client):
    c = seed(db, [("UPI-X PAYMENT", -10000)])
    categorize_pending(db, c.id, llm=unsure, sleep=no_sleep)
    tid = db.query(Transaction).one().id

    assert client.post(f"/transactions/{tid}/review", json={"account_code": "NOPE"}).status_code == 422
    wrong_way = client.post(f"/transactions/{tid}/review", json={"account_code": "REV_OTHER"})
    assert wrong_way.status_code == 422 and "direction" in wrong_way.json()["detail"]

    ok = client.post(f"/transactions/{tid}/review", json={"account_code": "exp_other"})
    assert ok.status_code == 200
    t = ok.json()["transaction"]
    assert (t["account_code"], t["source"], t["status"], t["confidence"]) == (
        "EXP_OTHER", "human", "reviewed", 1.0,
    )


def test_review_error_paths(db, client):
    c = seed(db, [("UPI-X PAYMENT", -10000)])
    tid = db.query(Transaction).one().id
    # not categorized yet
    assert client.post(f"/transactions/{tid}/review", json={"account_code": "EXP_OTHER"}).status_code == 409
    assert client.post("/transactions/999/review", json={"account_code": "EXP_OTHER"}).status_code == 404
    categorize_pending(db, c.id, llm=unsure, sleep=no_sleep)
    # keyword that is not in the narration
    bad = client.post(
        f"/transactions/{tid}/review",
        json={"account_code": "EXP_OTHER", "save_rule": True, "rule_keyword": "SOMETHING ELSE"},
    )
    assert bad.status_code == 422


def test_saved_rule_resolves_siblings_and_future_lines(db, client):
    c = seed(
        db,
        [
            ("UPI-RAHUL TRADERS-PAYMENT", -450000, 1),
            ("UPI-RAHUL TRADERS REF 2", -460000, 2),
            ("UPI-RAHUL TRADERS REFUND", 100000, 3),  # money in: must not be auto-resolved as expense
            ("IMPS-VENDOR ABC-INV 442", -1800000, 4),
        ],
    )
    categorize_pending(db, c.id, llm=unsure, sleep=no_sleep)
    first = db.query(Transaction).filter_by(narration="UPI-RAHUL TRADERS-PAYMENT").one()

    r = client.post(
        f"/transactions/{first.id}/review",
        json={"account_code": "EXP_OTHER", "save_rule": True},
    ).json()
    assert r["rule_saved"] == "RAHUL TRADERS" and r["other_lines_resolved"] == 1

    db.expire_all()
    by = {t.narration: t for t in db.query(Transaction).all()}
    assert by["UPI-RAHUL TRADERS REF 2"].status == "auto_approved"
    assert by["UPI-RAHUL TRADERS REF 2"].source == "rule"
    assert by["UPI-RAHUL TRADERS REFUND"].status == "needs_review"
    assert by["IMPS-VENDOR ABC-INV 442"].status == "needs_review"
    assert db.query(ClientRule).count() == 1

    # a new statement line is handled by the learned rule with no LLM call
    seed_more = Transaction(
        client_id=c.id,
        txn_date=first.txn_date,
        narration="UPI-RAHUL TRADERS-SEPT",
        amount_paise=-5000,
        dedupe_key="new",
    )
    db.add(seed_more)
    db.commit()
    stats = categorize_pending(db, c.id, llm=boom, sleep=no_sleep)
    assert stats["rules"] == 1 and stats["auto_approved"] == 1
    db.refresh(seed_more)
    assert seed_more.account_code == "EXP_OTHER"


def test_status_counts(db, client):
    c = seed(db, [("AWS INDIA", -100), ("UPI-X", -100)])
    categorize_pending(db, c.id, llm=unsure, sleep=no_sleep)
    assert client.get(f"/clients/{c.id}/status").json() == {
        "auto_approved": 1, "needs_review": 1, "total": 2,
    }
