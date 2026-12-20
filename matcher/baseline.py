"""Step 1: the baseline, before anything else.

Exact match on normalised surname plus full postcode. No scoring, no model,
no thresholds.

This number is the one every later result is measured against. A matcher that
cannot beat it is not worth its complexity, and without it there is no way to
tell whether a 0.94 F1 is good work or an easy dataset.

It should find most of the easy matches and miss nearly all the hard ones.
That is the point: the gap it leaves is the problem statement for the rest of
Phase 3.

Run:  python matcher/baseline.py
"""

from __future__ import annotations

from collections import defaultdict

from dataset import load, report, score
from normalise import norm_name, norm_postcode


def baseline_pairs(donations, declarations) -> set[tuple[str, str]]:
    """Every pair agreeing exactly on normalised surname and postcode."""
    index = defaultdict(list)
    for d in declarations:
        key = (norm_name(d.last_name), norm_postcode(d.postcode))
        if all(key):
            index[key].append(d.record_id)

    pairs = set()
    for don in donations:
        key = (norm_name(don.last_name), norm_postcode(don.postcode))
        for decl_id in index.get(key, ()):
            pairs.add((don.record_id, decl_id))
    return pairs


def surname_only_pairs(donations, declarations) -> set[tuple[str, str]]:
    """Surname alone, ignoring the postcode.

    Not a serious candidate. It is here to show what happens when a blocking
    key is too loose: recall rises, precision collapses, and the review queue
    becomes longer than doing the job by hand.
    """
    index = defaultdict(list)
    for d in declarations:
        key = norm_name(d.last_name)
        if key:
            index[key].append(d.record_id)

    pairs = set()
    for don in donations:
        for decl_id in index.get(norm_name(don.last_name), ()):
            pairs.add((don.record_id, decl_id))
    return pairs


def main() -> None:
    donations, declarations, truth = load()

    print(f"donations     {len(donations):,}")
    print(f"declarations  {len(declarations):,}")
    print(f"all possible pairs {len(donations) * len(declarations):,} "
          f"(why blocking is not optional)")

    report(
        "BASELINE  exact surname + full postcode",
        score(baseline_pairs(donations, declarations), truth),
    )
    report(
        "too loose  surname only, for contrast",
        score(surname_only_pairs(donations, declarations), truth),
    )


if __name__ == "__main__":
    main()
