# Decisions

Why each real choice was made. Written as the choice was made, not afterwards.

---

## 1. The rules engine is not an LLM

**Date:** 18 December 2026
**Choice:** HMRC eligibility is decided by pure Python functions. No model is
called anywhere in `rules/`.

HMRC audits Gift Aid claims, and charities must keep declaration records for
six years after the most recent donation claimed on. That means every decision
has to be reproducible years later and explainable to a finance officer to the
penny.

An LLM cannot give that. It is non-deterministic, its reasoning cannot be
re-derived from the inputs, and a changed model version silently changes past
answers. A rules engine can be re-run on the same inputs in 2032 and give the
same output, with the HMRC paragraph attached to each decision.

The LLM is used in exactly one place in this project: drafting the email that
asks a donor for a missing declaration. That is language work, where a model
belongs.

---

## 2. Rules return a list of results, not a boolean

**Choice:** `assess_gift_aid` returns a `Verdict` holding every `RuleResult`,
each with `rule_id`, `passed`, `reason` and `hmrc_reference`.

A boolean would be smaller and useless. The app has to show a user *why* a
donation was included or excluded, and the claim export has to carry the
reasoning for audit. Returning the whole trail makes the explanation a
by-product of the decision rather than something reconstructed afterwards,
which is where explanations normally drift out of line with the code.

---

## 3. `today` is a parameter, never read from the clock

**Choice:** every function that needs the current date takes `today` as a
keyword argument.

Claim windows depend on today's date, so a function that reads the clock gives
a different answer on a different day and cannot be tested. Passing it in
means an old claim can be re-run and will reproduce the answer it gave at the
time, which is what an audit asks for.

---

## 4. Benefit tiers taken from legislation, not from guidance summaries

**Choice:** the relevant value test is implemented from Income Tax Act 2007
s.418(2), and the aggregate value test from s.418(3).

Several secondary sources state the tiers differently, and some published
tables still show the pre-2019 thresholds (£25 flat for £101–£1,000, and so
on). Going to the statute removed the ambiguity:

- Gift of £100 or less: limit is 25% of the gift
- Gift over £100: limit is £25 plus 5% of the excess
- Overall cap: £2,500

The pre-2019 version is a trap worth knowing about, because it is still the
first result on several accountancy sites.

---

## 5. Single-donation declarations are read narrowly

**Date:** 18 December 2026
**Status:** ambiguity, resolved by choice. Flag this if the project is ever
reviewed by someone with tax expertise.

A declaration with `scope = "single"` is treated as covering donations made on
the declaration date only. The guidance is clear that a single-donation
declaration covers one gift, but the data model links a declaration to a donor
rather than to a specific donation, so "which gift" has to be inferred.

Matching on the date is the cautious reading: it can only ever *under*-claim.
The alternative, treating the nearest donation as the covered one, risks
attaching a declaration to the wrong gift, which would put an invalid claim in
front of HMRC.

This follows the project's general rule that the two errors do not cost the
same: a missed match costs money the charity never had, a wrong match costs
them a penalty.

---

## 6. A cancellation takes effect on the day itself

**Choice:** a donation made **on** the cancellation date is not covered.

The guidance does not spell out the boundary. The same caution applies: if the
donor withdrew the declaration that day, treating the day as covered risks
claiming on a gift the donor had already withdrawn consent for.

---

## 7. Scheme-level GASDS limits are a separate function

**Choice:** `assess_gasds` handles per-donation rules. `assess_gasds_claim`
handles the £8,000 annual cap and the 10x matching rule.

Those two cannot be decided one donation at a time: whether a given small
donation is claimable depends on every other small donation in the tax year
and on the size of the Gift Aid claim behind it. Forcing them into a
per-donation function would have meant passing running totals around and
would have produced answers that changed depending on processing order.

---

## 8. Donations already claimed are excluded by an internal rule

**Choice:** `not_already_claimed` is in the rule list, labelled
`internal control` rather than carrying an HMRC reference.

It is not one of HMRC's conditions. It stops the tool proposing money the
charity has already received, which would otherwise show up as a duplicate
claim. Labelling it honestly keeps the HMRC references meaning what they say.

---

## 9. Ground truth and the rules engine stay independent

**Date:** 18 December 2026
**Choice:** `data/generate.py` implements declaration coverage and the benefit
tests separately from `rules/eligibility.py`, rather than importing them.

Duplicated logic is normally a smell. Here it is the point: `rules/crosscheck.py`
compares the two, and if they shared code it would be comparing the engine
with itself and proving nothing.

It earned its keep immediately. The first run disagreed on 177 of 12,000
donations, all on `declaration_in_force`. The cause was the generator treating
single-donation declarations as covering everything after their date, while
the engine read them narrowly per decision 5. The generator was wrong, and it
was also dating single declarations at random, which left them covering
nothing real. Both were fixed by drafting donations first and dating each
single-donation declaration to an actual gift.

The second run agrees on all 12,000.

A disagreement found here costs an hour. The same disagreement found after the
matcher is built on top would look like a model problem and cost days.
