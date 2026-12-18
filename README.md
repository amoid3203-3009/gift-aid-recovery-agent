# Gift Aid Recovery Agent

Finds Gift Aid a UK charity is entitled to but has not claimed, and explains
every decision in terms of the HMRC rule it rests on.

Around **£560m of Gift Aid goes unclaimed each year** in the UK. A large share
of it is not refused — it is simply never matched to a donor. A donation comes
in under "J. Smith" with no address, a declaration sits in the CRM under
"Jonathan Smith" at a postcode he moved away from three years ago, and nobody
joins them up. The money then expires quietly: a claim can only be made for
four years after the end of the tax year the donation fell in.

This project does that matching, applies the eligibility rules, and drafts the
claim — with a reason the charity's finance team can audit.

---

## Status

| Phase | What it is | State |
|---|---|---|
| 1 | Synthetic donor/donation/declaration data | **Done** |
| 2 | Eligibility rules engine | **Done** |
| 3 | Record matcher | Next |
| 4 | LLM claim drafter | |
| 5 | Power App + agent | |
| 6 | Evaluation harness | |
| 7 | Ship | |

**Tests:** 31/31 passing.
**Cross-check:** the rules engine and the data generator agree on all 12,000
donations (see *Why there are two implementations* below).

---

## The numbers

Run `python data/generate.py`, then `python rules/crosscheck.py`:

```
people (ground truth)         2,000
donor CRM records             2,087   (87 duplicates)
declarations                  1,206
donations                    12,000

recoverable now                 998 donations   GBP    94,073.79
chase candidates              2,606 donations   GBP   263,070.37 if declarations obtained
GASDS candidates                513 donations
outside the 4-year window     2,103 donations   (must be excluded)
```

The £94k is the answer the matcher has to rediscover from messy records
without being told. The £263k is the pile where a declaration was never
obtained — real money, but it needs the donor's consent, not a better
algorithm.

---

## Layout

```
data/
  names.py            Name pools by naming convention, nickname dictionary
  generate.py         Synthetic data generator (stdlib only, seeded)
  out/                Generated CSVs (gitignored, regenerable)
rules/
  eligibility.py      The rules engine
  test_eligibility.py 31 hand-worked tests
  crosscheck.py       Runs the engine over all 12,000 rows vs ground truth
docs/
  DATA_NOTICE.md      UK GDPR position and the synthetic data design
  DECISIONS.md        Every judgement call, dated, with its reasoning
```

---

## Design decisions worth knowing

### The rules engine is not an LLM

Eligibility is a decision about someone's money that HMRC can audit for six
years. It is a few dozen deterministic conditions over dates and amounts. A
language model would make it slower, more expensive, and non-reproducible, and
would buy nothing. The LLM's job in this system is drafting prose for a human
to approve — never deciding whether money is claimable.

### Rules return a trail, not a boolean

Every check returns a `RuleResult` carrying `rule_id`, `passed`, `reason` and
`hmrc_reference`. A verdict is the full list. "Not eligible" is never useful
on its own; "not eligible because the declaration was cancelled on 10 Sep 2024
and the donation is dated 14 Sep 2024" is what a finance officer can act on.

### `today` is a parameter, never the clock

Claim windows and GASDS windows are date arithmetic against today. If the
engine read the system clock, tests would pass in December and fail in April.
Every entry point takes `today` as a keyword argument.

### Why there are two implementations

`data/generate.py` works out eligibility separately from `rules/eligibility.py`
rather than importing it. Duplicated logic is normally a smell; here it is the
point. `crosscheck.py` compares the two, and if they shared code it would be
comparing the engine with itself and proving nothing.

It earned its keep on the first run: 177 of 12,000 disagreed, all on
single-donation declarations, and the generator turned out to be wrong twice
over. Two independently written implementations agreeing on 12,000 rows is a
much stronger claim than either passing its own tests.

Full reasoning for all of the above, with dates, is in `docs/DECISIONS.md`.

---

## Data and UK GDPR

**No real donor data is used anywhere in this project.** Every person,
donation and declaration is generated. Synthetic records that describe no real
person are not personal data, so UK GDPR does not apply to them — which is
precisely why the project is built this way.

The generator uses reserved test identifiers throughout: `@example.com`,
`@example.org` and `@example.net` (IANA, RFC 2606), the Ofcom drama phone
range 07700 900000–900999, and invented street names. Postcodes pair a real
public outward code with a generated inward code, so they look right and route
nowhere.

`docs/DATA_NOTICE.md` has the full position, including what would change if
this were ever pointed at a real charity's records — controller/processor
roles, lawful basis, DPIA, retention.

### Fairness

Records carry a `name_origin_group` label. It is an attribute of a fictional
record and is **never a model feature**. It exists so that match rates can be
measured per group, because the nickname dictionary is deliberately
Anglophone-heavy — "Jonathan/Jon" is in it, equivalents in other naming
conventions largely are not. A matcher trained on this data will be better at
Anglophone names, and the point is to measure that gap rather than discover it
in production.

The Phase 1 baseline, by recoverable donations: anglophone 624, south_asian
159, eastern_european 90, west_african 60, chinese 38, arabic 27.

---

## Running it

Python 3.11+. Phases 1 and 2 need no third-party packages at all.

```bash
python data/generate.py        # writes data/out/
python rules/test_eligibility.py   # 31 tests
python rules/crosscheck.py     # engine vs ground truth, all 12,000 rows
```

---

## Not tax advice

This is a portfolio project. It is not tax advice and must not be used to
submit a real Gift Aid claim without a qualified person checking it. HMRC
references in the code point at the rule each check is modelled on; they are
not a substitute for reading the guidance or taking advice.

---

## Licence

MIT. See `LICENSE`.
