from datetime import date

from app.models import Client, Transaction


def seed(db, rows, name="Acme"):
    """rows: (narration, amount_paise) or (narration, amount_paise, day)."""
    c = Client(name=name)
    db.add(c)
    db.commit()
    for i, row in enumerate(rows):
        narration, amount = row[0], row[1]
        day = row[2] if len(row) > 2 else i + 1
        db.add(
            Transaction(
                client_id=c.id,
                txn_date=date(2026, 7, day),
                narration=narration,
                amount_paise=amount,
                dedupe_key=f"k{i}-{narration}",
            )
        )
    db.commit()
    return c


def reply(code, conf):
    return f'{{"account_code": "{code}", "confidence": {conf}}}'


def unsure(system, user):
    return reply("UNSURE", 0)


def boom(system, user):
    raise AssertionError("LLM must not be called here")


no_sleep = lambda _s: None
