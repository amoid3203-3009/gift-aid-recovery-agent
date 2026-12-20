"""Loading, and the definition of what counts as a true match.

This module exists so that the baseline, the blocker, the feature extractor
and the evaluation all agree on one definition of ground truth. Getting this
wrong quietly is the classic way to produce a record linkage score that looks
good and means nothing.

What the matcher is being asked to do
-------------------------------------
Decide whether a donation record and a declaration record describe the SAME
PERSON. That is all.

It is deliberately NOT asked whether the donation is claimable. A declaration
can belong to the right person and still not cover the donation: it may have
been signed afterwards, or cancelled, or be a single-donation declaration for
a different gift. Those are date and scope questions with exact answers, and
rules/eligibility.py already answers them.

Keeping the two apart means a matching mistake and a rules mistake can never
be confused for one another in the evaluation, and it keeps the audit trail
honest: the model's confidence attaches to "this is Jonathan Smith", never to
"HMRC owes you GBP 5".
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "data" / "out"


@dataclass(frozen=True)
class Record:
    """One side of a candidate pair: a donation or a declaration.

    Both sides carry the same captured fields, which is the whole reason the
    problem is hard. The CRM does not know which spelling is right.
    """
    record_id: str
    title: str
    first_name: str
    last_name: str
    address_line1: str
    city: str
    postcode: str
    email: str
    # Donations only.
    donation_date: str = ""
    # Declarations only.
    declaration_date: str = ""


def _read(name: str) -> list[dict]:
    with open(OUT / name, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _record(row: dict, id_field: str, **extra) -> Record:
    return Record(
        record_id=row[id_field],
        title=row.get("title", ""),
        first_name=row.get("first_name", ""),
        last_name=row.get("last_name", ""),
        address_line1=row.get("address_line1", ""),
        city=row.get("city", ""),
        postcode=row.get("postcode", ""),
        email=row.get("email", ""),
        **extra,
    )


def load():
    """Returns donations, declarations, and the same-person truth map.

    truth maps a donation_id to the set of declaration_ids belonging to the
    same person. It is a set, not a single id, because a person can hold
    more than one declaration (an enduring one plus a single-donation one,
    or a replacement signed after a house move). Scoring against a single
    "correct" declaration would mark a perfectly good link wrong.
    """
    donations = [
        _record(r, "donation_id", donation_date=r["donation_date"])
        for r in _read("donations.csv")
    ]
    declarations = [
        _record(r, "declaration_id", declaration_date=r["declaration_date"])
        for r in _read("declarations.csv")
    ]

    decl_person = {
        r["declaration_id"]: r["true_person_id"]
        for r in _read("declaration_truth.csv")
    }
    donation_person = {
        r["donation_id"]: r["true_person_id"]
        for r in _read("ground_truth.csv")
    }

    by_person: dict[str, set[str]] = {}
    for decl_id, person in decl_person.items():
        by_person.setdefault(person, set()).add(decl_id)

    truth = {
        d.record_id: by_person.get(donation_person[d.record_id], set())
        for d in donations
    }
    return donations, declarations, truth


def score(predicted: set[tuple[str, str]],
          truth: dict[str, set[str]]) -> dict:
    """Precision, recall and F1 over (donation_id, declaration_id) pairs.

    Accuracy is deliberately not reported. Almost every possible pair is a
    non-match, so a model that answers "no" to everything scores about 99.9%
    and is worthless.

    Also reports linked_donations: the share of donations that have at least
    one true declaration and were linked to one of them. That is the number
    a charity actually cares about, and it can differ from pair recall when a
    person holds several declarations.
    """
    true_pairs = {
        (don_id, decl_id)
        for don_id, decls in truth.items()
        for decl_id in decls
    }
    tp = len(predicted & true_pairs)
    fp = len(predicted - true_pairs)
    fn = len(true_pairs - predicted)

    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0

    linkable = {d for d, decls in truth.items() if decls}
    linked = {d for d, _ in predicted} & linkable

    return {
        "true_pairs": len(true_pairs),
        "predicted_pairs": len(predicted),
        "tp": tp, "fp": fp, "fn": fn,
        "precision": precision, "recall": recall, "f1": f1,
        "linkable_donations": len(linkable),
        "linked_donations": len(linked),
        "linked_share": len(linked) / len(linkable) if linkable else 0.0,
    }


def report(name: str, s: dict) -> None:
    print(f"\n{name}")
    print(f"  true pairs            {s['true_pairs']:>9,}")
    print(f"  predicted pairs       {s['predicted_pairs']:>9,}")
    print(f"  true positives        {s['tp']:>9,}")
    print(f"  false positives       {s['fp']:>9,}")
    print(f"  false negatives       {s['fn']:>9,}")
    print(f"  precision             {s['precision']:>9.4f}")
    print(f"  recall                {s['recall']:>9.4f}")
    print(f"  F1                    {s['f1']:>9.4f}")
    print(f"  donations linked      {s['linked_donations']:>9,} "
          f"of {s['linkable_donations']:,}  ({s['linked_share']:.1%})")
