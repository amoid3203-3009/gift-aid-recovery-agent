"""Step 2: blocking.

14,472,000 possible pairs is not a scoring problem, it is a scaling problem.
Blocking generates a candidate set with cheap keys, and only those candidates
are scored.

Two numbers matter, and they pull against each other:

  pair completeness  the share of TRUE pairs that survive blocking. This is a
                     hard ceiling on the recall of every model trained
                     downstream. A pair thrown away here can never be
                     recovered, however good the classifier is.

  reduction ratio    the share of all possible pairs that were discarded. How
                     much work was saved.

Reporting completeness is the step most tutorials skip. They block, train,
watch recall plateau at 0.82, and then spend a week tuning the model when the
blocker threw 18% of the answers away before training started.

Run:  python matcher/blocking.py
"""

from __future__ import annotations

from collections import defaultdict

import jellyfish

from dataset import load
from normalise import email_domain, norm_name, outward_code


# --------------------------------------------------------------------------
# Keys
# --------------------------------------------------------------------------

def key_outward(rec) -> str | None:
    """Same postcode district. Survives a house move within the area and any
    inward-code typo, which between them are the most common address drift."""
    out = outward_code(rec.postcode)
    return f"out:{out}" if out else None


def key_initial_soundex(rec) -> str | None:
    """First initial plus Soundex of surname.

    Soundex alone is too coarse. Pairing it with the first initial cuts the
    block size by roughly a factor of twenty while keeping sound-alike
    surnames together, which is what catches Shaikh/Sheikh and Smyth/Smith.
    """
    first = norm_name(rec.first_name)
    last = norm_name(rec.last_name)
    if not first or not last:
        return None
    return f"snd:{first[0]}{jellyfish.soundex(last)}"


def key_email_domain_initial(rec) -> str | None:
    """Email domain plus first initial.

    Weakest of the three on this dataset, and honestly so: the generator only
    issues three reserved domains (example.com/.org/.net), so the key carries
    far less signal here than it would against a real CRM full of distinct
    employer and provider domains. Kept because it is the only key that works
    when the name is badly mangled AND the postcode has changed, and because
    removing it would flatter the completeness figure on synthetic data in a
    way that would not survive contact with real records.
    """
    dom = email_domain(rec.email)
    first = norm_name(rec.first_name)
    if not dom or not first:
        return None
    return f"dom:{dom}|{first[0]}"


KEYS = (key_outward, key_initial_soundex, key_email_domain_initial)


# --------------------------------------------------------------------------
# Candidate generation
# --------------------------------------------------------------------------

def candidate_pairs(donations, declarations, keys=KEYS) -> set[tuple[str, str]]:
    """Union of every block, across every key."""
    index: dict[str, list[str]] = defaultdict(list)
    for decl in declarations:
        for key_fn in keys:
            k = key_fn(decl)
            if k:
                index[k].append(decl.record_id)

    pairs: set[tuple[str, str]] = set()
    for don in donations:
        for key_fn in keys:
            k = key_fn(don)
            if k:
                for decl_id in index.get(k, ()):
                    pairs.add((don.record_id, decl_id))
    return pairs


def completeness(pairs: set[tuple[str, str]], truth: dict[str, set[str]]) -> dict:
    true_pairs = {
        (don_id, decl_id)
        for don_id, decls in truth.items()
        for decl_id in decls
    }
    kept = pairs & true_pairs
    return {
        "candidates": len(pairs),
        "true_pairs": len(true_pairs),
        "true_kept": len(kept),
        "true_lost": len(true_pairs - pairs),
        "pair_completeness": len(kept) / len(true_pairs) if true_pairs else 0.0,
    }


def main() -> None:
    donations, declarations, truth = load()
    total_possible = len(donations) * len(declarations)

    print(f"all possible pairs  {total_possible:,}\n")

    print("each key on its own")
    for key_fn in KEYS:
        pairs = candidate_pairs(donations, declarations, keys=(key_fn,))
        c = completeness(pairs, truth)
        print(f"  {key_fn.__name__:28} "
              f"candidates {c['candidates']:>9,}   "
              f"completeness {c['pair_completeness']:.4f}")

    pairs = candidate_pairs(donations, declarations)
    c = completeness(pairs, truth)
    rr = 1 - c["candidates"] / total_possible

    print(f"\nunion of all three keys")
    print(f"  candidate pairs       {c['candidates']:>9,}")
    print(f"  reduction ratio       {rr:>9.4f}   "
          f"({c['candidates'] / total_possible:.2%} of all pairs kept)")
    print(f"  true pairs kept       {c['true_kept']:>9,} of {c['true_pairs']:,}")
    print(f"  true pairs lost       {c['true_lost']:>9,}")
    print(f"  PAIR COMPLETENESS     {c['pair_completeness']:>9.4f}"
          f"   <- recall ceiling for every model below")
    print(f"\n  pairs per donation    {c['candidates'] / len(donations):>9.1f}")


if __name__ == "__main__":
    main()
