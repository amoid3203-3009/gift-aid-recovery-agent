"""Step 3: features.

One row per candidate pair. Every feature has to be explainable to a finance
officer in one sentence, because the point of this system is that a human can
see why a match was proposed.

Design notes worth keeping:

* Two features were measured, found redundant, and removed. metaphone_surname
  correlated with soundex_surname at 0.990 (variance inflation factor 50 for
  each), so the pair made both coefficients meaningless while adding nothing.
  email_local_similarity correlated with email_missing at -0.923, and is in
  any case an artefact of this dataset: the generator builds email addresses
  out of names, so the feature smuggles in name agreement a second time and
  would not behave the same against a real CRM. Keeping either would have left
  a model whose coefficients cannot be explained, which is the only reason
  logistic regression was preferred in the first place.

* The three-valued postcode comparison (exact / outward only / neither) is
  encoded as two binary columns rather than one 0-1-2 column. An ordinal
  column tells logistic regression that the gap from "neither" to "outward"
  is the same size as the gap from "outward" to "exact", which is not true:
  an exact postcode is far stronger evidence than a shared district.

* Missingness gets its own column wherever a similarity is computed on a
  field that can be blank. A Levenshtein score of 0.0 means "these addresses
  disagree"; a blank address also scores 0.0 but means "no evidence either
  way". Without the flag the model cannot tell those apart, and 6.2% of
  donations have no address line while 19.8% have no email.

* n_competing is the ambiguity signal. A donation whose block holds 2
  candidate declarations is a different problem from one whose block holds
  40. Without it the model sees each pair in isolation and cannot learn to be
  more cautious when a surname is common. This is the feature that separates
  a considered solution from a stock tutorial.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import jellyfish
import numpy as np
from rapidfuzz.distance import JaroWinkler, Levenshtein

from nicknames import equivalent_names
from normalise import (
    email_domain, email_local, house_number, inward_code, norm_address,
    norm_name, norm_postcode, outward_code,
)

FEATURE_NAMES = [
    "jw_surname",
    "jw_forename",
    "nickname_hit",
    "soundex_surname",
    "postcode_exact",
    "postcode_outward_only",
    "address_similarity",
    "address_missing",
    "house_number_match",
    "email_exact",
    "email_missing",
    "declaration_precedes_donation",
    "n_competing",
]


@dataclass(frozen=True)
class Prepared:
    """A record with every normalisation done once, not once per pair.

    With 1.1m candidate pairs and each record appearing in many of them,
    normalising inside the pair loop would dominate the runtime.
    """
    record_id: str
    first: str
    last: str
    soundex: str
    metaphone: str
    postcode: str
    outward: str
    inward: str
    address: str
    house: str
    email: str
    email_local: str
    email_domain: str
    date: str


def prepare(rec, date_field: str) -> Prepared:
    last = norm_name(rec.last_name)
    email = (rec.email or "").strip().lower()
    return Prepared(
        record_id=rec.record_id,
        first=norm_name(rec.first_name),
        last=last,
        soundex=jellyfish.soundex(last) if last else "",
        metaphone=jellyfish.metaphone(last) if last else "",
        postcode=norm_postcode(rec.postcode),
        outward=outward_code(rec.postcode),
        inward=inward_code(rec.postcode),
        address=norm_address(rec.address_line1),
        house=house_number(rec.address_line1),
        email=email,
        email_local=email_local(email),
        email_domain=email_domain(email),
        date=getattr(rec, date_field, "") or "",
    )


def pair_features(don: Prepared, decl: Prepared, n_competing: int) -> list[float]:
    """The feature row for one candidate pair."""

    # Names.
    jw_surname = JaroWinkler.normalized_similarity(don.last, decl.last) \
        if don.last and decl.last else 0.0
    jw_forename = JaroWinkler.normalized_similarity(don.first, decl.first) \
        if don.first and decl.first else 0.0
    nickname_hit = float(equivalent_names(don.first, decl.first))
    soundex_surname = float(bool(don.soundex) and don.soundex == decl.soundex)

    # Postcode, three-valued as two binaries.
    both_pc = bool(don.postcode and decl.postcode)
    postcode_exact = float(both_pc and don.postcode == decl.postcode)
    postcode_outward_only = float(
        both_pc and don.postcode != decl.postcode and don.outward == decl.outward
    )

    # Address.
    address_missing = float(not (don.address and decl.address))
    address_similarity = (
        Levenshtein.normalized_similarity(don.address, decl.address)
        if don.address and decl.address else 0.0
    )
    house_number_match = float(bool(don.house) and don.house == decl.house)

    # Email.
    email_missing = float(not (don.email and decl.email))
    email_exact = float(bool(don.email) and don.email == decl.email)

    # Chronology. A declaration signed after the donation cannot cover it
    # under an ordinary enduring declaration, so this is strong negative
    # evidence for a pair being USEFUL. It is kept as a feature rather than a
    # hard filter because the matcher answers "same person", and a later
    # declaration still identifies the same person. rules/eligibility.py is
    # what refuses the claim.
    declaration_precedes_donation = float(
        bool(don.date and decl.date) and decl.date <= don.date
    )

    return [
        jw_surname,
        jw_forename,
        nickname_hit,
        soundex_surname,
        postcode_exact,
        postcode_outward_only,
        address_similarity,
        address_missing,
        house_number_match,
        email_exact,
        email_missing,
        declaration_precedes_donation,
        float(n_competing),
    ]


def build(donations, declarations, pairs, truth):
    """Feature matrix, labels, and the pair list in matching order.

    Returns (X, y, pair_list) where pair_list[i] is the
    (donation_id, declaration_id) tuple for row i.
    """
    dons = {d.record_id: prepare(d, "donation_date") for d in donations}
    decls = {d.record_id: prepare(d, "declaration_date") for d in declarations}

    pair_list = sorted(pairs)
    competing = Counter(don_id for don_id, _ in pair_list)

    X = np.empty((len(pair_list), len(FEATURE_NAMES)), dtype=np.float32)
    y = np.empty(len(pair_list), dtype=np.int8)

    for i, (don_id, decl_id) in enumerate(pair_list):
        X[i] = pair_features(dons[don_id], decls[decl_id], competing[don_id])
        y[i] = 1 if decl_id in truth.get(don_id, ()) else 0

    return X, y, pair_list


def main() -> None:
    from dataset import load
    from blocking import candidate_pairs

    donations, declarations, truth = load()
    pairs = candidate_pairs(donations, declarations)
    X, y, pair_list = build(donations, declarations, pairs, truth)

    print(f"rows      {X.shape[0]:,}")
    print(f"features  {X.shape[1]}")
    print(f"positives {int(y.sum()):,}  ({y.mean():.4%})")
    print(f"negatives {int((y == 0).sum()):,}")
    print(f"\nclass imbalance is {int((y == 0).sum() / max(y.sum(), 1)):,}:1 "
          f"-- this is why accuracy is a meaningless metric here\n")

    print(f"{'feature':34} {'mean|pos':>10} {'mean|neg':>10} {'separation':>11}")
    for j, name in enumerate(FEATURE_NAMES):
        mp = X[y == 1, j].mean()
        mn = X[y == 0, j].mean()
        print(f"{name:34} {mp:>10.4f} {mn:>10.4f} {mp - mn:>11.4f}")


if __name__ == "__main__":
    main()
