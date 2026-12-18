"""HMRC Gift Aid and GASDS eligibility rules.

DESIGN RULE: no LLM touches this module. Pure functions, no I/O, no network,
no randomness, no clock. Same input, same output, every time.

HMRC can audit a Gift Aid claim, and charities must keep declaration records
for six years after the most recent donation claimed on. A decision that
cannot be reproduced is a decision that cannot be defended, so eligibility is
decided by code a person can read and re-run, not by a model.

Every rule returns a RuleResult carrying its reason and its HMRC reference.
A donation's verdict is the full list of results, never a bare boolean: the
app shows that list, and the claim export carries it.

References (checked 18 December 2026):
  ITA 2007 s.418   benefit limits, Conditions A and B
                   https://www.legislation.gov.uk/ukpga/2007/3/section/418
  Chapter 3        Gift Aid, declarations and donor benefits
                   https://www.gov.uk/government/publications/charities-detailed-guidance-notes/chapter-3-gift-aid
  Chapter 6.5      4-year claim limit
                   https://www.gov.uk/government/publications/charities-detailed-guidance-notes/chapter-6-claims-and-returns
  Chapter 8        Gift Aid Small Donations Scheme from 6 April 2017
                   https://www.gov.uk/government/publications/charities-detailed-guidance-notes/chapter-8-the-gift-aid-small-donations-scheme-from-6-april-2017

NOT TAX ADVICE. This flags candidates for a person to check. See
docs/DATA_NOTICE.md.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

# --------------------------------------------------------------------------
# Thresholds, each with the source that sets it
# --------------------------------------------------------------------------

GIFT_AID_RATE = 0.25            # 25p per £1 (basic rate 20%: 20/80)

BENEFIT_TIER_1_LIMIT = 100.00   # ITA 2007 s.418(2)(a)
BENEFIT_TIER_1_RATE = 0.25      # 25% of a gift of £100 or less
BENEFIT_TIER_2_BASE = 25.00     # s.418(2)(b): £25 ...
BENEFIT_TIER_2_RATE = 0.05      # ... plus 5% of the excess over £100
BENEFIT_OVERALL_CAP = 2500.00   # s.418(3): aggregate limit, also caps tier 2

CLAIM_WINDOW_YEARS = 4          # Chapter 6.5
GASDS_WINDOW_YEARS = 2          # GASDS claims run to a shorter deadline

GASDS_MAX_DONATION = 30.00      # Chapter 8: small donations of £30 or less
GASDS_ANNUAL_DONATION_CAP = 8000.00   # Chapter 8.1.8: £8,000 of donations ...
GASDS_MATCHING_MULTIPLE = 10          # ... and no more than 10x the Gift Aid claim
GASDS_ELIGIBLE_METHODS = frozenset({"cash", "contactless"})


# --------------------------------------------------------------------------
# Types
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class RuleResult:
    rule_id: str
    passed: bool
    reason: str
    hmrc_reference: str


@dataclass(frozen=True)
class Verdict:
    """Every rule that was applied, in the order it was applied."""
    results: tuple[RuleResult, ...]

    @property
    def passed(self) -> bool:
        return all(r.passed for r in self.results)

    @property
    def failures(self) -> tuple[RuleResult, ...]:
        return tuple(r for r in self.results if not r.passed)

    def explain(self) -> str:
        mark = {True: "pass", False: "FAIL"}
        return "\n".join(
            f"  [{mark[r.passed]}] {r.rule_id:<28} {r.reason}  ({r.hmrc_reference})"
            for r in self.results
        )


@dataclass(frozen=True)
class Donation:
    donation_id: str
    amount: float
    donation_date: date
    method: str
    benefit_value: float = 0.0
    already_claimed: bool = False


@dataclass(frozen=True)
class Declaration:
    declaration_id: str
    declaration_date: date
    scope: str                      # "enduring" or "single"
    cancelled_date: date | None = None


# --------------------------------------------------------------------------
# Tax year arithmetic. The UK tax year runs 6 April to 5 April.
# --------------------------------------------------------------------------

def tax_year_end(d: date) -> date:
    """The 5 April that closes the tax year containing `d`."""
    return date(d.year + 1, 4, 5) if d >= date(d.year, 4, 6) else date(d.year, 4, 5)


def tax_year_label(d: date) -> str:
    end = tax_year_end(d)
    return f"{end.year - 1}/{str(end.year)[2:]}"


def claim_deadline(d: date, years: int = CLAIM_WINDOW_YEARS) -> date:
    """Last day a claim covering a donation made on `d` may be made.

    Chapter 6.5: within 4 years of the end of the tax year (charitable trusts)
    or accounting period (other charities and CASCs) the donation relates to.
    Tax year ends are always 5 April, so adding years is safe.
    """
    end = tax_year_end(d)
    return date(end.year + years, end.month, end.day)


# --------------------------------------------------------------------------
# Benefit limits
# --------------------------------------------------------------------------

def relevant_value_limit(amount: float) -> float:
    """Maximum benefit a single donation of `amount` may carry.

    ITA 2007 s.418(2): 25% of a gift of £100 or less; otherwise £25 plus 5%
    of the excess, subject to the overall £2,500 restriction.
    """
    if amount <= BENEFIT_TIER_1_LIMIT:
        return round(amount * BENEFIT_TIER_1_RATE, 2)
    tiered = BENEFIT_TIER_2_BASE + (amount - BENEFIT_TIER_1_LIMIT) * BENEFIT_TIER_2_RATE
    return round(min(tiered, BENEFIT_OVERALL_CAP), 2)


# --------------------------------------------------------------------------
# Gift Aid
# --------------------------------------------------------------------------

def declaration_covers(declaration: Declaration, when: date) -> bool:
    """Whether a declaration is in force for a donation made on `when`.

    An enduring declaration covers donations from its date until cancellation.
    A single-donation declaration covers only its own date. See
    docs/DECISIONS.md for why the single case is read that way.
    """
    if when < declaration.declaration_date:
        return False
    if declaration.cancelled_date and when >= declaration.cancelled_date:
        return False
    if declaration.scope == "single":
        return when == declaration.declaration_date
    return True


def assess_gift_aid(
    donation: Donation,
    declaration: Declaration | None,
    *,
    today: date,
    prior_benefits_this_tax_year: float = 0.0,
) -> Verdict:
    """Apply every Gift Aid rule to one donation.

    `today` is passed in rather than read from the clock so the result is
    reproducible: re-running an old claim must give the old answer.
    `prior_benefits_this_tax_year` is the value of benefits already given to
    the same donor by the same charity in the same tax year, for s.418(3).
    """
    out: list[RuleResult] = []

    # 1. A declaration must exist.
    out.append(RuleResult(
        "declaration_exists",
        declaration is not None,
        "Declaration on file" if declaration
        else "No Gift Aid declaration found for this donor",
        "Chapter 3.6",
    ))

    # 2. ...and be in force on the date of the donation.
    if declaration is not None:
        covers = declaration_covers(declaration, donation.donation_date)
        if donation.donation_date < declaration.declaration_date:
            why = (f"Donation {donation.donation_date} precedes declaration "
                   f"{declaration.declaration_date}")
        elif declaration.cancelled_date and donation.donation_date >= declaration.cancelled_date:
            why = (f"Declaration cancelled {declaration.cancelled_date}, donation "
                   f"{donation.donation_date} falls on or after it")
        elif declaration.scope == "single" and not covers:
            why = (f"Single-donation declaration dated {declaration.declaration_date} "
                   f"does not cover a donation on {donation.donation_date}")
        else:
            why = f"Declaration {declaration.declaration_id} in force on {donation.donation_date}"
        out.append(RuleResult("declaration_in_force", covers, why, "Chapter 3.6"))

    # 3. The claim must be in time.
    deadline = claim_deadline(donation.donation_date)
    in_time = today <= deadline
    out.append(RuleResult(
        "claim_window",
        in_time,
        f"Tax year {tax_year_label(donation.donation_date)} closes "
        f"{tax_year_end(donation.donation_date)}, claim deadline {deadline}"
        + ("" if in_time else f" — passed as at {today}"),
        "Chapter 6.5",
    ))

    # 4. Relevant value test: this donation's own benefit.
    limit = relevant_value_limit(donation.amount)
    within = donation.benefit_value <= limit
    out.append(RuleResult(
        "benefit_relevant_value",
        within,
        f"Benefit £{donation.benefit_value:.2f} against limit £{limit:.2f} "
        f"on a £{donation.amount:.2f} gift",
        "ITA 2007 s.418(2)",
    ))

    # 5. Aggregate value test: benefits across the tax year.
    aggregate = prior_benefits_this_tax_year + donation.benefit_value
    agg_ok = aggregate <= BENEFIT_OVERALL_CAP
    out.append(RuleResult(
        "benefit_aggregate_value",
        agg_ok,
        f"Benefits this tax year total £{aggregate:.2f} against the "
        f"£{BENEFIT_OVERALL_CAP:,.2f} cap",
        "ITA 2007 s.418(3)",
    ))

    # 6. Not already claimed. Flagged, not a rule of HMRC's: it stops the
    #    tool proposing money the charity has already had.
    out.append(RuleResult(
        "not_already_claimed",
        not donation.already_claimed,
        "Not previously claimed" if not donation.already_claimed
        else "Already claimed, excluded to avoid a duplicate claim",
        "internal control",
    ))

    return Verdict(tuple(out))


def gift_aid_value(donation: Donation) -> float:
    return round(donation.amount * GIFT_AID_RATE, 2)


# --------------------------------------------------------------------------
# GASDS
# --------------------------------------------------------------------------

def assess_gasds(
    donation: Donation,
    declaration: Declaration | None,
    *,
    today: date,
) -> Verdict:
    """Whether a donation is a candidate for a GASDS top-up payment.

    GASDS needs no declaration, which is the point of it. A donation that a
    declaration already covers belongs in a Gift Aid claim instead, so it is
    not treated as a GASDS candidate here.
    """
    out: list[RuleResult] = []

    covered = declaration is not None and declaration_covers(declaration, donation.donation_date)
    out.append(RuleResult(
        "gasds_no_declaration",
        not covered,
        "No declaration in force, so GASDS may apply" if not covered
        else "A declaration covers this donation: claim Gift Aid, not GASDS",
        "Chapter 8.1.3",
    ))

    small = donation.amount <= GASDS_MAX_DONATION
    out.append(RuleResult(
        "gasds_small_donation",
        small,
        f"£{donation.amount:.2f} against the £{GASDS_MAX_DONATION:.2f} limit",
        "Chapter 8",
    ))

    method_ok = donation.method in GASDS_ELIGIBLE_METHODS
    out.append(RuleResult(
        "gasds_eligible_method",
        method_ok,
        f"Method '{donation.method}'"
        + ("" if method_ok else " is not cash or contactless"),
        "Chapter 8.1.2",
    ))

    deadline = claim_deadline(donation.donation_date, GASDS_WINDOW_YEARS)
    in_time = today <= deadline
    out.append(RuleResult(
        "gasds_window",
        in_time,
        f"GASDS deadline {deadline}" + ("" if in_time else f" — passed as at {today}"),
        "Chapter 8",
    ))

    return Verdict(tuple(out))


def assess_gasds_claim(
    small_donations_total: float,
    gift_aid_donations_claimed: float,
) -> Verdict:
    """Scheme-level GASDS limits, which apply to a claim and not a donation.

    Kept separate from assess_gasds on purpose: these two rules cannot be
    decided one donation at a time.
    """
    out: list[RuleResult] = []

    under_cap = small_donations_total <= GASDS_ANNUAL_DONATION_CAP
    out.append(RuleResult(
        "gasds_annual_cap",
        under_cap,
        f"£{small_donations_total:,.2f} of small donations against the "
        f"£{GASDS_ANNUAL_DONATION_CAP:,.2f} annual limit "
        f"(top-up up to £{GASDS_ANNUAL_DONATION_CAP * GIFT_AID_RATE:,.2f})",
        "Chapter 8.1.8",
    ))

    matching_limit = gift_aid_donations_claimed * GASDS_MATCHING_MULTIPLE
    matched = small_donations_total <= matching_limit
    out.append(RuleResult(
        "gasds_matching_rule",
        matched,
        f"£{small_donations_total:,.2f} of small donations against "
        f"{GASDS_MATCHING_MULTIPLE}x the £{gift_aid_donations_claimed:,.2f} "
        f"Gift Aid claim (£{matching_limit:,.2f})",
        "Chapter 8",
    ))

    return Verdict(tuple(out))


def gasds_claimable_total(small_donations_total: float,
                          gift_aid_donations_claimed: float) -> float:
    """Small donations a charity may actually claim on, after both limits."""
    allowed = min(small_donations_total,
                  GASDS_ANNUAL_DONATION_CAP,
                  gift_aid_donations_claimed * GASDS_MATCHING_MULTIPLE)
    return round(max(allowed, 0.0), 2)
