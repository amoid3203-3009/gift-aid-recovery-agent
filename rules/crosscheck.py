"""Cross-check the rules engine against the generator's known answers.

The generator wrote ground_truth.csv from facts it already held: it knows
which declaration it created for which person. The rules engine arrives at an
answer independently, from the HMRC rules.

Where the two disagree, one of them is wrong. Finding out which is the point
of this script, and it is cheaper to find out now than after the matcher is
built on top.

Run:  python rules/crosscheck.py
"""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

from eligibility import Declaration, Donation, assess_gift_aid, tax_year_label

TODAY = date(2026, 12, 18)
OUT = Path(__file__).resolve().parent.parent / "data" / "out"


def load(name: str) -> list[dict]:
    with open(OUT / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main() -> int:
    donations = {d["donation_id"]: d for d in load("donations.csv")}
    truth = load("ground_truth.csv")
    decls = {d["declaration_id"]: d for d in load("declarations.csv")}

    agree = 0
    disagree: list[tuple[str, bool, bool, str]] = []
    # Aggregate benefits per (person, tax year), the s.418(3) test.
    prior: dict[tuple[str, str], float] = {}

    # Process in date order so "prior benefits this tax year" means prior.
    truth_sorted = sorted(truth, key=lambda t: donations[t["donation_id"]]["donation_date"])

    for t in truth_sorted:
        d = donations[t["donation_id"]]
        when = date.fromisoformat(d["donation_date"])
        key = (t["true_person_id"], tax_year_label(when))

        decl = None
        if t["covering_declaration_id"]:
            r = decls[t["covering_declaration_id"]]
            decl = Declaration(
                r["declaration_id"],
                date.fromisoformat(r["declaration_date"]),
                r["scope"],
                date.fromisoformat(r["cancelled_date"]) if r["cancelled_date"] else None,
            )

        donation = Donation(
            d["donation_id"], float(d["amount"]), when, d["method"],
            float(d["benefit_value"]), d["already_claimed"] == "true",
        )

        verdict = assess_gift_aid(donation, decl, today=TODAY,
                                  prior_benefits_this_tax_year=prior.get(key, 0.0))
        prior[key] = prior.get(key, 0.0) + donation.benefit_value

        expected = t["recoverable_now"] == "true"
        got = verdict.passed
        if expected == got:
            agree += 1
        else:
            why = ", ".join(r.rule_id for r in verdict.failures) or "none"
            disagree.append((d["donation_id"], expected, got, why))

    total = len(truth_sorted)
    print(f"cross-check of rules/eligibility.py against data/out/ground_truth.csv")
    print(f"  donations checked   {total:>7,}")
    print(f"  agree               {agree:>7,}  ({agree / total:.2%})")
    print(f"  disagree            {len(disagree):>7,}")

    if disagree:
        reasons: dict[str, int] = {}
        for _, exp, _, why in disagree:
            k = f"ground truth says {'recoverable' if exp else 'not'}, engine fails on: {why}"
            reasons[k] = reasons.get(k, 0) + 1
        print("\n  disagreements by cause")
        for k, n in sorted(reasons.items(), key=lambda kv: -kv[1]):
            print(f"    {n:>6,}  {k}")
        print("\n  first five")
        for did, exp, got, why in disagree[:5]:
            print(f"    {did}  expected={exp}  engine={got}  failing={why}")

    return 0 if not disagree else 1


if __name__ == "__main__":
    raise SystemExit(main())
