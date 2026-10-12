"""Generate a synthetic bank statement for a fictional SaaS startup. No real data."""
import csv
import random
from datetime import date
from decimal import Decimal
from pathlib import Path

rng = random.Random(42)
MONTHS = [(2026, 7, "JUL"), (2026, 8, "AUG"), (2026, 9, "SEP")]
OPENING_PAISE = 40_00_000 * 100  # Rs 40 lakh


def inr(rupees: int, paise: int = 0) -> int:
    return rupees * 100 + paise


def rand_inr(lo: int, hi: int) -> int:
    return inr(rng.randint(lo, hi), rng.randint(0, 99))


def build() -> list[tuple[date, str, int]]:
    txns: list[tuple[date, str, int]] = []

    def add(y: int, m: int, d: int, narration: str, delta: int) -> None:
        txns.append((date(y, m, d), narration, delta))

    for idx, (y, m, mon) in enumerate(MONTHS):
        growth = 1 + 0.15 * idx
        if idx == 1:
            add(y, m, 2, "NEFT-INWARD-SEED TRANCHE-INVESTOR LLP", inr(75_00_000))
        for n, sal in enumerate([150000, 120000, 100000, 80000, 60000], start=1):
            add(y, m, 28, f"NEFT-SALARY {mon}26-EMP{n:02d}", -inr(sal))
        add(y, m, 5, f"NEFT-RENT-WEWORK BLR {mon}26", -inr(125000))
        add(y, m, rng.randint(8, 12), f"AWS INDIA 8822 {mon}26", -rand_inr(60000, 90000))
        add(y, m, 3, "GOOGLE WORKSPACE IND", -inr(7500))
        add(y, m, 4, "SLACK TECHNOLOGIES", -inr(12000))
        add(y, m, 4, "NOTION LABS", -inr(4800))
        add(y, m, 6, "GITHUB INC", -inr(9200))
        for _ in range(2):
            add(y, m, rng.randint(10, 25), "GOOGLE ADS 4455", -rand_inr(20000, 45000))
        add(y, m, rng.randint(10, 25), "META ADS INDIA", -rand_inr(15000, 35000))
        for _ in range(rng.randint(8, 10)):
            add(
                y, m, rng.randint(1, 27),
                f"RAZORPAY SETTLEMENT SETL{rng.randint(10**7, 10**8 - 1)}",
                int(rand_inr(30000, 90000) * growth),
            )
        add(y, m, 15, "STRIPE PAYOUT 2255", int(rand_inr(150000, 250000) * growth))
        add(y, m, 20, f"GST PMT CBIC {mon}26", -rand_inr(35000, 60000))
        add(y, m, 7, f"TDS PAYMENT NSDL {mon}26", -rand_inr(28000, 40000))
        add(y, m, 28, f"BANK CHARGES {mon}26", -inr(118))
        add(y, m, 12, f"NEFT-PROF FEES-CA FIRM {mon}26", -inr(25000))
        # ambiguous lines that should reach the LLM or the review queue
        add(y, m, 14, "UPI-RAHUL TRADERS-PAYMENT", -inr(4500))
        add(y, m, 17, "IMPS-VENDOR ABC-INV 442", -rand_inr(15000, 22000))
        for _ in range(3):
            add(y, m, rng.randint(1, 27), "UBER INDIA TECH", -rand_inr(250, 900))
        if idx != 1:
            add(y, m, 18, "NEFT-ZENITH CONSULTING-INV 17", -inr(40000))
        if idx == 1:
            add(y, m, 19, "MAKEMYTRIP INDIA", -inr(18400))
            add(y, m, 25, "TRF TO OWN SAVINGS A/C", -inr(5_00_000))
        if idx == 2:
            add(y, m, 21, "NEFT-CR-UNKNOWN REF 99812", inr(55000))
    return txns


def write(path: Path) -> int:
    txns = sorted(build(), key=lambda t: t[0])
    balance = OPENING_PAISE
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Date", "Narration", "Debit", "Credit", "Balance"])
        for d, narration, delta in txns:
            balance += delta
            assert balance >= 0, f"balance went negative on {d}"
            debit = f"{Decimal(-delta) / 100:.2f}" if delta < 0 else ""
            credit = f"{Decimal(delta) / 100:.2f}" if delta > 0 else ""
            w.writerow(
                [d.strftime("%d-%m-%Y"), narration, debit, credit, f"{Decimal(balance) / 100:.2f}"]
            )
    return len(txns)


if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "sample_data" / "acme_labs_jul_sep_2026.csv"
    print(f"Wrote {write(out)} transactions to {out}")
