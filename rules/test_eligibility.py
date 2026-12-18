"""Hand-worked HMRC cases for rules/eligibility.py.

Every case below was worked out by hand from the HMRC reference named in the
test, then written as a test. The engine was written to satisfy them, not the
other way round.

All 26 must pass. Not 25 of 26. A rule that is genuinely ambiguous in the
guidance is not a failing test, it is an entry in docs/DECISIONS.md recording
which reading was taken and why.

Run:  python rules/test_eligibility.py
 or:  pytest rules/test_eligibility.py
"""

from __future__ import annotations

from datetime import date

from eligibility import (
    BENEFIT_OVERALL_CAP, Declaration, Donation,
    assess_gasds, assess_gasds_claim, assess_gift_aid,
    claim_deadline, gasds_claimable_total, relevant_value_limit,
    tax_year_end, tax_year_label,
)

TODAY = date(2026, 12, 18)

ENDURING = Declaration("D1", date(2023, 6, 1), "enduring")
CANCELLED = Declaration("D2", date(2023, 6, 1), "enduring", date(2024, 9, 10))
SINGLE = Declaration("D3", date(2023, 6, 1), "single")


def gift(amount=50.0, when=date(2024, 1, 15), method="card",
         benefit=0.0, claimed=False) -> Donation:
    return Donation("G1", amount, when, method, benefit, claimed)


def check(verdict, rule_id: str) -> bool:
    return next(r.passed for r in verdict.results if r.rule_id == rule_id)


# --- tax year arithmetic --------------------------------------------------

def test_01_tax_year_end_before_6_april():
    """A donation on 5 April falls in the tax year closing that day."""
    assert tax_year_end(date(2024, 4, 5)) == date(2024, 4, 5)
    assert tax_year_label(date(2024, 4, 5)) == "2023/24"


def test_02_tax_year_end_on_6_april():
    """6 April opens the next tax year."""
    assert tax_year_end(date(2024, 4, 6)) == date(2025, 4, 5)
    assert tax_year_label(date(2024, 4, 6)) == "2024/25"


# --- declarations (Chapter 3.6) -------------------------------------------

def test_03_valid_enduring_declaration_claimable():
    v = assess_gift_aid(gift(), ENDURING, today=TODAY)
    assert v.passed, v.explain()


def test_04_no_declaration_fails():
    v = assess_gift_aid(gift(), None, today=TODAY)
    assert not check(v, "declaration_exists")


def test_05_donation_day_before_declaration_fails():
    v = assess_gift_aid(gift(when=date(2023, 5, 31)), ENDURING, today=TODAY)
    assert not check(v, "declaration_in_force")


def test_06_donation_on_declaration_date_passes():
    v = assess_gift_aid(gift(when=date(2023, 6, 1)), ENDURING, today=TODAY)
    assert check(v, "declaration_in_force")


def test_07_donation_day_before_cancellation_passes():
    v = assess_gift_aid(gift(when=date(2024, 9, 9)), CANCELLED, today=TODAY)
    assert check(v, "declaration_in_force")


def test_08_donation_on_cancellation_date_fails():
    """Cancellation takes effect on the day, so the day itself is out."""
    v = assess_gift_aid(gift(when=date(2024, 9, 10)), CANCELLED, today=TODAY)
    assert not check(v, "declaration_in_force")


def test_09_donation_day_after_cancellation_fails():
    v = assess_gift_aid(gift(when=date(2024, 9, 11)), CANCELLED, today=TODAY)
    assert not check(v, "declaration_in_force")


def test_10_single_declaration_covers_its_own_date():
    v = assess_gift_aid(gift(when=date(2023, 6, 1)), SINGLE, today=TODAY)
    assert check(v, "declaration_in_force")


def test_11_single_declaration_does_not_cover_a_later_donation():
    """See docs/DECISIONS.md: single-donation declarations read narrowly."""
    v = assess_gift_aid(gift(when=date(2023, 7, 1)), SINGLE, today=TODAY)
    assert not check(v, "declaration_in_force")


# --- claim window (Chapter 6.5) -------------------------------------------

def test_12_claim_deadline_is_four_years_after_tax_year_end():
    assert claim_deadline(date(2022, 6, 1)) == date(2027, 4, 5)


def test_13_donation_exactly_on_the_deadline_passes():
    """Tax year 2021/22 closed 5 April 2022, so the deadline is 5 April 2026."""
    v = assess_gift_aid(gift(when=date(2021, 6, 1)), ENDURING,
                        today=date(2026, 4, 5))
    assert check(v, "claim_window")


def test_14_donation_one_day_past_the_deadline_fails():
    v = assess_gift_aid(gift(when=date(2021, 6, 1)), ENDURING,
                        today=date(2026, 4, 6))
    assert not check(v, "claim_window")


# --- relevant value test (ITA 2007 s.418(2)) ------------------------------

def test_15_benefit_limit_tier_one():
    """A gift of £100 or less: 25% of the gift."""
    assert relevant_value_limit(100.00) == 25.00
    assert relevant_value_limit(40.00) == 10.00


def test_16_benefit_limit_tier_two():
    """Over £100: £25 plus 5% of the excess. £500 -> 25 + 20 = £45."""
    assert relevant_value_limit(500.00) == 45.00


def test_17_benefit_limit_overall_cap():
    """Tier two is capped at £2,500, reached at a gift of £49,600."""
    assert relevant_value_limit(49_600.00) == BENEFIT_OVERALL_CAP
    assert relevant_value_limit(1_000_000.00) == BENEFIT_OVERALL_CAP


def test_18_benefit_exactly_at_the_limit_passes():
    v = assess_gift_aid(gift(amount=100.0, benefit=25.00), ENDURING, today=TODAY)
    assert check(v, "benefit_relevant_value")


def test_19_benefit_one_penny_over_fails():
    v = assess_gift_aid(gift(amount=100.0, benefit=25.01), ENDURING, today=TODAY)
    assert not check(v, "benefit_relevant_value")


def test_20_benefit_at_tier_two_boundary():
    passes = assess_gift_aid(gift(amount=500.0, benefit=45.00), ENDURING, today=TODAY)
    fails = assess_gift_aid(gift(amount=500.0, benefit=45.01), ENDURING, today=TODAY)
    assert check(passes, "benefit_relevant_value")
    assert not check(fails, "benefit_relevant_value")


# --- aggregate value test (ITA 2007 s.418(3)) -----------------------------

def test_21_aggregate_benefits_just_under_the_cap_pass():
    v = assess_gift_aid(gift(amount=10_000.0, benefit=500.00), ENDURING,
                        today=TODAY, prior_benefits_this_tax_year=2000.00)
    assert check(v, "benefit_aggregate_value")


def test_22_aggregate_benefits_over_the_cap_fail():
    """£2,100 already given plus £500 now exceeds the £2,500 aggregate cap,
    even though £500 is inside this donation's own relevant value limit."""
    v = assess_gift_aid(gift(amount=10_000.0, benefit=500.00), ENDURING,
                        today=TODAY, prior_benefits_this_tax_year=2100.00)
    assert check(v, "benefit_relevant_value")
    assert not check(v, "benefit_aggregate_value")


# --- duplicate control ----------------------------------------------------

def test_23_already_claimed_is_excluded():
    v = assess_gift_aid(gift(claimed=True), ENDURING, today=TODAY)
    assert not check(v, "not_already_claimed")
    assert not v.passed


# --- GASDS (Chapter 8) ----------------------------------------------------

def test_24_gasds_thirty_pounds_cash_is_a_candidate():
    """£30.00 exactly is inside the limit. The date is deliberately recent:
    GASDS runs to a 2-year deadline, so the default 2024 date used elsewhere
    in this file is already out of time as at TODAY."""
    v = assess_gasds(gift(amount=30.00, method="cash", when=date(2026, 9, 1)),
                     None, today=TODAY)
    assert v.passed, v.explain()


def test_25_gasds_one_penny_over_is_not():
    v = assess_gasds(gift(amount=30.01, method="cash"), None, today=TODAY)
    assert not check(v, "gasds_small_donation")


def test_26_gasds_contactless_allowed_card_not():
    ok = assess_gasds(gift(amount=20.00, method="contactless"), None, today=TODAY)
    no = assess_gasds(gift(amount=20.00, method="card"), None, today=TODAY)
    assert check(ok, "gasds_eligible_method")
    assert not check(no, "gasds_eligible_method")


def test_27_gasds_not_used_when_a_declaration_covers_the_gift():
    v = assess_gasds(gift(amount=20.00, method="cash"), ENDURING, today=TODAY)
    assert not check(v, "gasds_no_declaration")


def test_28_gasds_window_is_two_years():
    """Tax year 2023/24 closed 5 April 2024, so GASDS runs out 5 April 2026."""
    inside = assess_gasds(gift(amount=10.0, method="cash", when=date(2023, 6, 1)),
                          None, today=date(2026, 4, 5))
    outside = assess_gasds(gift(amount=10.0, method="cash", when=date(2023, 6, 1)),
                           None, today=date(2026, 4, 6))
    assert check(inside, "gasds_window")
    assert not check(outside, "gasds_window")


def test_29_gasds_annual_cap():
    v = assess_gasds_claim(small_donations_total=8_000.01,
                           gift_aid_donations_claimed=5_000.00)
    assert not check(v, "gasds_annual_cap")


def test_30_gasds_matching_rule():
    """£1,000 of small donations needs £100 of Gift Aid donations behind it."""
    ok = assess_gasds_claim(1_000.00, 100.00)
    no = assess_gasds_claim(1_000.01, 100.00)
    assert check(ok, "gasds_matching_rule")
    assert not check(no, "gasds_matching_rule")


def test_31_gasds_claimable_total_applies_the_binding_limit():
    assert gasds_claimable_total(5_000.00, 100.00) == 1_000.00   # matching binds
    assert gasds_claimable_total(9_000.00, 5_000.00) == 8_000.00  # annual cap binds
    assert gasds_claimable_total(500.00, 5_000.00) == 500.00      # neither binds


# --------------------------------------------------------------------------

if __name__ == "__main__":
    tests = sorted((n, f) for n, f in globals().items() if n.startswith("test_"))
    failed = []
    for name, fn in tests:
        try:
            fn()
            print(f"  pass  {name}")
        except AssertionError as e:
            failed.append(name)
            print(f"  FAIL  {name}\n        {e}")
    print(f"\n{len(tests) - len(failed)}/{len(tests)} passed")
    raise SystemExit(1 if failed else 0)
