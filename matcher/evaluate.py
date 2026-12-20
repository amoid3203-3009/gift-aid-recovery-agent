"""Fairness evaluation: does the matcher work equally well for everyone?

Run after train.py:  python matcher/evaluate.py

Overall recall of 0.99 can hide a group the model is far worse at. This
breaks performance down by the naming convention each fictional donor's name
was drawn from, which is the question the project exists to be able to answer.

name_origin_group is read from ground truth for evaluation only. It is not a
feature, it is not available to the model, and the matcher never sees it.
Measuring a gap requires knowing which records belong to which group;
predicting with it would be the thing this check exists to prevent.

Why a gap is expected, structurally
-----------------------------------
The nickname dictionary in nicknames.py is Anglophone. A donor who gives as
"Bob" is resolved to "Robert"; a donor who gives as "Mo" rather than
"Muhammad" is not. The drift rates are comparable across groups, so any group
without dictionary coverage loses the benefit of that feature entirely.

Finding the gap is the point. Reporting the headline number alone would hide
it, and a charity deploying this needs to know which of its donors the tool
serves worst.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from dataset import OUT, load
from nicknames import equivalent_names, known
from normalise import norm_name

HERE = Path(__file__).resolve().parent
OUTDIR = HERE / "out"


def main() -> None:
    metrics = json.loads((OUTDIR / "metrics.json").read_text())
    high = metrics["high_threshold"]

    donations, declarations, truth = load()
    dmap = {d.record_id: d for d in donations}
    lmap = {d.record_id: d for d in declarations}
    group = {
        r["donation_id"]: r["name_origin_group"]
        for r in csv.DictReader(open(OUT / "ground_truth.csv"))
    }

    scored = list(csv.DictReader(open(OUTDIR / "scored_pairs.csv")))

    # ---- per group, on the held-out test split only --------------------
    test = [r for r in scored if r["split"] == "test"]

    linkable: dict[str, set[str]] = {}
    linked: dict[str, set[str]] = {}
    reviewed: dict[str, set[str]] = {}
    auto_pairs: dict[str, int] = {}
    auto_fp: dict[str, int] = {}

    test_donations = {r["donation_id"] for r in test}
    for don_id in test_donations:
        g = group[don_id]
        if truth.get(don_id):
            linkable.setdefault(g, set()).add(don_id)

    for r in test:
        g = group[r["donation_id"]]
        if r["bucket"] == "auto":
            auto_pairs[g] = auto_pairs.get(g, 0) + 1
            if r["is_true_match"] == "1":
                linked.setdefault(g, set()).add(r["donation_id"])
            else:
                auto_fp[g] = auto_fp.get(g, 0) + 1
        elif r["bucket"] == "review" and r["is_true_match"] == "1":
            reviewed.setdefault(g, set()).add(r["donation_id"])

    print(f"operating threshold {high:.4f}   (held-out test split only)\n")
    print(f"{'group':20} {'linkable':>9} {'linked':>8} {'recall':>8} "
          f"{'auto prec':>10} {'to review':>10}")

    groups = sorted(linkable, key=lambda g: -len(linkable[g]))
    for g in groups:
        n = len(linkable[g])
        got = len(linked.get(g, set()))
        fp = auto_fp.get(g, 0)
        ap = auto_pairs.get(g, 0)
        prec = (ap - fp) / ap if ap else 0.0
        print(f"{g:20} {n:>9,} {got:>8,} {got / n:>8.3f} {prec:>10.3f} "
              f"{len(reviewed.get(g, set())):>10,}")

    tot_n = sum(len(v) for v in linkable.values())
    tot_got = sum(len(v) for v in linked.values())
    tot_ap = sum(auto_pairs.values())
    tot_fp = sum(auto_fp.values())
    print(f"{'ALL':20} {tot_n:>9,} {tot_got:>8,} {tot_got / tot_n:>8.3f} "
          f"{(tot_ap - tot_fp) / tot_ap:>10.3f} "
          f"{sum(len(v) for v in reviewed.values()):>10,}")

    best = max(groups, key=lambda g: len(linked.get(g, set())) / len(linkable[g]))
    worst = min(groups, key=lambda g: len(linked.get(g, set())) / len(linkable[g]))
    br = len(linked.get(best, set())) / len(linkable[best])
    wr = len(linked.get(worst, set())) / len(linkable[worst])
    print(f"\n  best  {best} {br:.3f}")
    print(f"  worst {worst} {wr:.3f}")
    print(f"  GAP   {br - wr:.3f}")

    # ---- the mechanism: dictionary coverage, all splits ----------------
    print("\n" + "=" * 70)
    print("MECHANISM  nickname dictionary coverage of forename drift")
    print("=" * 70)
    print("Measured over every true pair, not just the test split.\n")
    print(f"{'group':20} {'true pairs':>11} {'drifted':>14} {'resolved':>16}")

    tot = {}
    drift = {}
    caught = {}
    in_dict = {}
    for don_id, decls in truth.items():
        if not decls:
            continue
        g = group[don_id]
        don = dmap[don_id]
        df = norm_name(don.first_name)
        for decl_id in decls:
            lf = norm_name(lmap[decl_id].first_name)
            tot[g] = tot.get(g, 0) + 1
            in_dict[g] = in_dict.get(g, 0) + int(known(lf))
            if df != lf:
                drift[g] = drift.get(g, 0) + 1
                if equivalent_names(df, lf):
                    caught[g] = caught.get(g, 0) + 1

    for g in sorted(tot, key=lambda x: -tot[x]):
        d = drift.get(g, 0)
        c = caught.get(g, 0)
        share = f"{c / d:.0%}" if d else "n/a"
        print(f"{g:20} {tot[g]:>11,} {d:>8,} ({d / tot[g]:>4.1%}) "
              f"{c:>9,} {share:>6}")

    print("\n  Legal first names present in the matcher's dictionary at all:")
    for g in sorted(tot, key=lambda x: -tot[x]):
        print(f"    {g:20} {in_dict.get(g, 0) / tot[g]:>6.1%}")


if __name__ == "__main__":
    main()
