"""Synthetic charity donation data for the Gift Aid Recovery Agent.

Method (see the build plan, Phase 1):
  1. Invent people with a true identity.
  2. Give each one donations and, usually, a Gift Aid declaration.
  3. Record the true answers in ground_truth.csv.
  4. Corrupt the captured identity fields the way real charity CRMs are corrupt.

The matcher is given donors.csv, donations.csv and declarations.csv.
It is never given ground_truth.csv. Only evaluate.py opens that.

Every record is invented. No real person is described. See docs/DATA_NOTICE.md.

Run:  python data/generate.py
"""

from __future__ import annotations

import csv
import random
import unicodedata
from itertools import takewhile
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from names import (
    CAMPAIGNS, CITIES, GROUP_WEIGHTS, NAME_POOLS, NICKNAMES,
    OUTWARD_CODES, STREETS, TITLES,
)

# --------------------------------------------------------------------------
# Config. Change these and re-run; every figure in the README comes from here.
# --------------------------------------------------------------------------

SEED = 20261217          # committed, so a fresh clone reproduces this dataset
N_PEOPLE = 2000
N_DONATIONS = 12000

TODAY = date(2026, 12, 17)
FIRST_DONATION = date(2021, 4, 6)   # start of tax year 2021/22

# Each corruption can be switched off independently. evaluate.py flips these
# one at a time for the ablation study, so keep them separable.
CORRUPTION = {
    "nickname":          0.08,  # Robert -> Bob on the donation but not the declaration
    "surname_change":    0.03,  # marriage or divorce part way through
    "typo":              0.05,  # transposed, doubled or dropped letter
    "postcode_format":   0.22,  # BD7 1DP / BD71DP / bd7 1dp
    "postcode_wrong":    0.01,  # genuinely the wrong postcode
    "house_move":        0.07,  # donations from two addresses
    "duplicate_donor":   0.04,  # same person entered twice in the CRM
    "missing_email":     0.20,
    "missing_address":   0.06,
    "accent_stripped":   0.35,  # Wójcik -> Wojcik, applied within affected groups
}

P_HAS_DECLARATION = 0.60      # share of people with a declaration on file
P_DECL_ENDURING = 0.82        # rest cover a single donation
P_DECL_CANCELLED = 0.09       # cancelled part way through
P_TICKED_NO_DECL = 0.12       # ticked the box, nothing on file: the chase pile
P_ALREADY_CLAIMED = 0.72      # of the donations that were claimable

METHODS = ["card", "cash", "contactless", "standing_order", "cheque", "online"]
METHOD_WEIGHTS = [0.34, 0.14, 0.09, 0.22, 0.04, 0.17]

GASDS_MAX = 30.00             # HMRC chapter 8: small donations of £30 or less
GIFT_AID_RATE = 0.25          # 25p per £1
BENEFIT_AGGREGATE_CAP = 2500.00  # ITA 2007 s.418(3)

OUT = Path(__file__).parent / "out"

rng = random.Random(SEED)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def weighted_choice(mapping: dict[str, float]) -> str:
    return rng.choices(list(mapping), weights=list(mapping.values()))[0]


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s)
                   if unicodedata.category(c) != "Mn")


def make_postcode() -> str:
    out = rng.choice(OUTWARD_CODES)
    return f"{out} {rng.randint(0, 9)}{rng.choice('ABDEFGHJLNPQRSTUWXYZ')}{rng.choice('ABDEFGHJLNPQRSTUWXYZ')}"


def city_for(postcode: str) -> str:
    # Take the leading letters only. Doing this on postcode.split()[0] breaks
    # on the no-space variants ("BD71DP" -> "BDDP"), which would silently
    # default those rows to one city and hand the model a fake signal.
    compact = postcode.replace(" ", "").upper()
    area = "".join(takewhile(str.isalpha, compact))
    return CITIES.get(area, "")


def random_date(start: date, end: date) -> date:
    span = (end - start).days
    return start if span <= 0 else start + timedelta(days=rng.randint(0, span))


def tax_year_end(d: date) -> date:
    """UK tax year runs 6 April to 5 April. Returns the 5 April that ends it."""
    return date(d.year + 1, 4, 5) if d >= date(d.year, 4, 6) else date(d.year, 4, 5)


def in_claim_window(d: date) -> bool:
    """HMRC chapter 6.5: claims within 4 years of the end of the tax year."""
    deadline = tax_year_end(d).replace(year=tax_year_end(d).year + 4)
    return TODAY <= deadline


def benefit_limit(amount: float) -> float:
    """Donor benefit limit.

    TODO (Phase 2): verify these tiers against HMRC detailed guidance
    chapter 3 and cite the paragraph in rules/eligibility.py. They are
    implemented here only so ground truth has a consistent answer.
    """
    if amount <= 100:
        return amount * 0.25
    return min(25 + (amount - 100) * 0.05, 2500)


def typo(s: str) -> str:
    if len(s) < 4:
        return s
    i = rng.randint(1, len(s) - 2)
    kind = rng.choice(["swap", "double", "drop"])
    if kind == "swap":
        return s[:i] + s[i + 1] + s[i] + s[i + 2:]
    if kind == "double":
        return s[:i] + s[i] + s[i:]
    return s[:i] + s[i + 1:]


def reformat_postcode(pc: str) -> str:
    return rng.choice([pc.replace(" ", ""), pc.lower(), pc.upper(),
                       pc.replace(" ", "  "), pc])


# --------------------------------------------------------------------------
# People: the ground truth the matcher never sees
# --------------------------------------------------------------------------

@dataclass
class Person:
    person_id: str
    group: str
    title: str
    first_name: str
    last_name: str
    later_surname: str | None
    surname_change_date: date | None
    street: str
    postcode: str
    later_street: str | None
    later_postcode: str | None
    move_date: date | None
    email: str | None
    phone: str
    nickname: str | None
    uses_accent: bool

    def surname_at(self, when: date) -> str:
        if self.later_surname and self.surname_change_date and when >= self.surname_change_date:
            return self.later_surname
        return self.last_name

    def address_at(self, when: date) -> tuple[str, str]:
        if self.later_street and self.move_date and when >= self.move_date:
            return self.later_street, self.later_postcode  # type: ignore[return-value]
        return self.street, self.postcode


_USED_EMAILS: set[str] = set()


def make_person(i: int) -> Person:
    group = weighted_choice(GROUP_WEIGHTS)
    male, female, surnames = NAME_POOLS[group]
    is_female = rng.random() < 0.52
    first = rng.choice(female if is_female else male)
    last = rng.choice(surnames)

    later_surname = surname_change_date = None
    if is_female and rng.random() < CORRUPTION["surname_change"]:
        later_surname = rng.choice(surnames)
        surname_change_date = random_date(FIRST_DONATION, TODAY)

    street = f"{rng.randint(1, 180)} {rng.choice(STREETS)}"
    postcode = make_postcode()

    later_street = later_postcode = move_date = None
    if rng.random() < CORRUPTION["house_move"]:
        later_street = f"{rng.randint(1, 180)} {rng.choice(STREETS)}"
        later_postcode = make_postcode()
        move_date = random_date(FIRST_DONATION, TODAY)

    # IANA-reserved example domains. Never a real mailbox.
    domain = rng.choice(["example.com", "example.org", "example.net"])
    # Unique per person, enforced. Two different people must never share an
    # address: a mailbox belongs to one person, and the matcher is entitled
    # to treat an exact email match as near-proof of identity.
    #
    # Without this, name-derived addresses collide whenever two people share
    # a name, and every such collision hands the matcher a false identity
    # signal. The first training run put 73 false positives in the auto-match
    # bucket on the test set and 59 of them were exactly this: strangers who
    # shared a surname and, through the generator, an inbox.
    email = None
    if rng.random() >= CORRUPTION["missing_email"]:
        stem = f"{strip_accents(first).lower()}.{strip_accents(last).lower()}"
        suffix = rng.choice(["", str(rng.randint(1, 99))])
        email = f"{stem}{suffix}@{domain}"
        bump = 1
        while email in _USED_EMAILS:
            bump += 1
            email = f"{stem}{suffix}{'' if suffix else ''}{bump}@{domain}"
        _USED_EMAILS.add(email)

    # Ofcom range reserved for drama and fiction (07700 900000-900999).
    phone = f"07700 900{rng.randint(0, 999):03d}"

    nickname = None
    if first in NICKNAMES and rng.random() < CORRUPTION["nickname"]:
        nickname = rng.choice(NICKNAMES[first])

    return Person(
        person_id=f"P{i:05d}", group=group,
        title=rng.choice(TITLES), first_name=first, last_name=last,
        later_surname=later_surname, surname_change_date=surname_change_date,
        street=street, postcode=postcode,
        later_street=later_street, later_postcode=later_postcode, move_date=move_date,
        email=email, phone=phone, nickname=nickname,
        uses_accent=group in ("eastern_european",) and rng.random() < CORRUPTION["accent_stripped"],
    )


# --------------------------------------------------------------------------
# Captured identity: what actually lands in a record, mess and all
# --------------------------------------------------------------------------

def capture(p: Person, when: date, *, allow_nickname: bool) -> dict:
    """Identity as a member of staff or a web form captured it on `when`."""
    first = p.nickname if (allow_nickname and p.nickname and rng.random() < 0.7) else p.first_name
    last = p.surname_at(when)
    street, postcode = p.address_at(when)

    if rng.random() < CORRUPTION["typo"]:
        last = typo(last)
    if rng.random() < CORRUPTION["typo"] / 2:
        first = typo(first)
    if rng.random() < CORRUPTION["postcode_format"]:
        postcode = reformat_postcode(postcode)
    if rng.random() < CORRUPTION["postcode_wrong"]:
        postcode = make_postcode()
    if rng.random() < CORRUPTION["missing_address"]:
        street = ""

    return {
        "title": p.title,
        "first_name": first,
        "last_name": last,
        "address_line1": street,
        "city": city_for(postcode) if postcode else "",
        "postcode": postcode,
        "email": p.email or "",
    }


# --------------------------------------------------------------------------
# Build
# --------------------------------------------------------------------------

@dataclass
class Declaration:
    declaration_id: str
    person_id: str
    declaration_date: date
    scope: str
    channel: str
    cancelled_date: date | None
    captured: dict = field(default_factory=dict)

    def covers(self, when: date) -> bool:
        """Mirrors rules/eligibility.declaration_covers, written separately.

        Deliberately not imported from the rules engine. If ground truth and
        the engine shared code, rules/crosscheck.py would compare the engine
        with itself and prove nothing.

        A single-donation declaration covers only its own date. See
        docs/DECISIONS.md entry 5.
        """
        if when < self.declaration_date:
            return False
        if self.cancelled_date and when >= self.cancelled_date:
            return False
        if self.scope == "single":
            return when == self.declaration_date
        return True


def build():
    people = [make_person(i) for i in range(1, N_PEOPLE + 1)]

    # --- draft the donations first ---------------------------------------
    # Donations are drafted before declarations so that a single-donation
    # declaration can be dated to an actual gift. Generating declarations
    # first and dating them at random leaves single-scope declarations
    # covering nothing, which is not how a charity's records look.
    drafts = []
    for _ in range(N_DONATIONS):
        p = rng.choice(people)
        when = random_date(FIRST_DONATION, TODAY)
        campaign = rng.choice(CAMPAIGNS)
        amount = round(rng.choice([
            rng.uniform(2, 25), rng.uniform(5, 60), rng.uniform(20, 150),
            rng.uniform(100, 600), rng.uniform(500, 2500),
        ]), 2)
        benefit = 0.0
        if campaign in ("Spring Raffle", "Summer Gala", "Community Fun Day"):
            benefit = round(amount * rng.choice([0.03, 0.10, 0.30, 0.45]), 2)
        drafts.append({
            "person": p, "when": when, "amount": amount, "campaign": campaign,
            "benefit": benefit, "method": rng.choices(METHODS, METHOD_WEIGHTS)[0],
        })
    drafts.sort(key=lambda d: d["when"])

    dates_by_person: dict[str, list[date]] = {}
    for d in drafts:
        dates_by_person.setdefault(d["person"].person_id, []).append(d["when"])

    # --- declarations -----------------------------------------------------
    declarations: list[Declaration] = []
    decl_by_person: dict[str, list[Declaration]] = {}
    n = 0
    for p in people:
        if rng.random() >= P_HAS_DECLARATION:
            continue
        gifts = dates_by_person.get(p.person_id, [])
        enduring = rng.random() < P_DECL_ENDURING or not gifts
        n += 1

        if enduring:
            # Most are captured at or near the first gift, so they cluster
            # early. A minority sign up later, which leaves earlier donations
            # uncovered: claimable only if a retrospective declaration is got.
            if gifts and rng.random() < 0.72:
                d_date = gifts[0]
            else:
                d_date = random_date(FIRST_DONATION, TODAY - timedelta(days=30))
        else:
            # A single-donation declaration is signed for one specific gift.
            d_date = rng.choice(gifts)

        cancelled = None
        earliest_cancel = d_date + timedelta(days=60)
        if enduring and earliest_cancel < TODAY and rng.random() < P_DECL_CANCELLED:
            cancelled = random_date(earliest_cancel, TODAY)

        d = Declaration(
            declaration_id=f"D{n:05d}", person_id=p.person_id,
            declaration_date=d_date,
            scope="enduring" if enduring else "single",
            channel=rng.choices(["paper", "online", "verbal"], [0.42, 0.50, 0.08])[0],
            cancelled_date=cancelled,
            captured=capture(p, d_date, allow_nickname=False),
        )
        declarations.append(d)
        decl_by_person.setdefault(p.person_id, []).append(d)

    # --- donor (CRM contact) records, with duplicates ---------------------
    donors = []
    k = 0
    for p in people:
        copies = 2 if rng.random() < CORRUPTION["duplicate_donor"] else 1
        for _ in range(copies):
            k += 1
            when = random_date(FIRST_DONATION, TODAY)
            rec = capture(p, when, allow_nickname=True)
            donors.append({
                "donor_id": f"C{k:05d}",
                **rec,
                "phone": p.phone,
                "created_date": when.isoformat(),
            })

    # --- donations --------------------------------------------------------
    # People who tick the Gift Aid box: everyone with a declaration, plus a
    # slice of those without. That second slice is the chase pile.
    ticks = {p.person_id for p in people
             if p.person_id in decl_by_person or rng.random() < P_TICKED_NO_DECL}

    donations, truth = [], []
    # Benefits already given to a person in a tax year, for the aggregate
    # value test (ITA 2007 s.418(3)). Drafts are in date order, so "prior"
    # genuinely means prior.
    prior_benefits: dict[tuple[str, int], float] = {}

    for j, draft in enumerate(drafts, start=1):
        p, when = draft["person"], draft["when"]
        method, amount = draft["method"], draft["amount"]
        campaign, benefit = draft["campaign"], draft["benefit"]

        ticked = p.person_id in ticks
        cov = next((d for d in decl_by_person.get(p.person_id, []) if d.covers(when)), None)

        ty_key = (p.person_id, tax_year_end(when).year)
        aggregate = prior_benefits.get(ty_key, 0.0) + benefit
        prior_benefits[ty_key] = aggregate

        eligible = (
            bool(cov)
            and in_claim_window(when)
            and benefit <= benefit_limit(amount)
            and aggregate <= BENEFIT_AGGREGATE_CAP
        )
        claimed = eligible and rng.random() < P_ALREADY_CLAIMED
        gasds = (not cov) and method in ("cash", "contactless") and amount <= GASDS_MAX

        donations.append({
            "donation_id": f"G{j:06d}",
            **capture(p, when, allow_nickname=True),
            "amount": f"{amount:.2f}",
            "donation_date": when.isoformat(),
            "method": method,
            "campaign": campaign,
            "gift_aid_ticked": str(ticked).lower(),
            "benefit_value": f"{benefit:.2f}",
            "already_claimed": str(claimed).lower(),
        })
        truth.append({
            "donation_id": f"G{j:06d}",
            "true_person_id": p.person_id,
            "name_origin_group": p.group,
            "covering_declaration_id": cov.declaration_id if cov else "",
            "eligible_gift_aid": str(eligible).lower(),
            "already_claimed": str(claimed).lower(),
            "recoverable_now": str(eligible and not claimed).lower(),
            "chase_candidate": str(ticked and not cov).lower(),
            "gasds_candidate": str(gasds).lower(),
            "gift_aid_value": f"{amount * GIFT_AID_RATE:.2f}" if eligible else "0.00",
        })

    # --- write ------------------------------------------------------------
    OUT.mkdir(parents=True, exist_ok=True)

    def dump(name: str, rows: list[dict]) -> None:
        with open(OUT / name, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)

    dump("donors.csv", donors)
    dump("donations.csv", donations)
    dump("declarations.csv", [{
        "declaration_id": d.declaration_id,
        **d.captured,
        "declaration_date": d.declaration_date.isoformat(),
        "scope": d.scope,
        "channel": d.channel,
        "cancelled_date": d.cancelled_date.isoformat() if d.cancelled_date else "",
    } for d in declarations])
    dump("ground_truth.csv", truth)

    # Ground-truth links for the matcher's evaluation: which person each
    # declaration really belongs to. Kept out of declarations.csv on purpose.
    dump("declaration_truth.csv", [
        {"declaration_id": d.declaration_id, "true_person_id": d.person_id}
        for d in declarations
    ])

    return people, donors, declarations, donations, truth


def summarise(people, donors, declarations, donations, truth) -> str:
    money = sum(float(t["gift_aid_value"]) for t in truth if t["recoverable_now"] == "true")
    n_rec = sum(1 for t in truth if t["recoverable_now"] == "true")
    chase = sum(1 for t in truth if t["chase_candidate"] == "true")
    chase_amt = sum(float(d["amount"]) for d, t in zip(donations, truth)
                    if t["chase_candidate"] == "true") * GIFT_AID_RATE
    gasds = sum(1 for t in truth if t["gasds_candidate"] == "true")
    out_of_window = sum(1 for d in donations
                        if not in_claim_window(date.fromisoformat(d["donation_date"])))

    lines = [
        "SYNTHETIC DATA. No real person is described.",
        "",
        f"  people (ground truth)      {len(people):>8,}",
        f"  donor CRM records          {len(donors):>8,}   ({len(donors) - len(people):,} duplicates)",
        f"  declarations               {len(declarations):>8,}",
        f"  donations                  {len(donations):>8,}",
        "",
        "  THE ANSWER THE MATCHER MUST REDISCOVER",
        f"  recoverable now            {n_rec:>8,} donations   GBP {money:>12,.2f}",
        f"  chase candidates           {chase:>8,} donations   GBP {chase_amt:>12,.2f} if declarations obtained",
        f"  GASDS candidates           {gasds:>8,} donations",
        f"  outside the 4-year window  {out_of_window:>8,} donations   (must be excluded)",
    ]
    by_group: dict[str, int] = {}
    for t in truth:
        if t["recoverable_now"] == "true":
            by_group[t["name_origin_group"]] = by_group.get(t["name_origin_group"], 0) + 1
    lines += ["", "  recoverable donations by name origin group (fairness baseline)"]
    for g, c in sorted(by_group.items(), key=lambda kv: -kv[1]):
        lines.append(f"    {g:<20} {c:>6,}")
    return "\n".join(lines)


if __name__ == "__main__":
    data = build()
    report = summarise(*data)
    print(report)
    (OUT / "SUMMARY.txt").write_text(report + "\n", encoding="utf-8")
