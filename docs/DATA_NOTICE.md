# Data notice

**Every record in this project is synthetic. No real person is described.**

The data is produced by `data/generate.py` from a fixed seed. Nothing is
derived from, sampled from, or trained on real charity records.

## Why UK GDPR does not apply to this dataset

UK GDPR governs personal data: information relating to an identified or
identifiable living individual. These records relate to invented people, so
they are not personal data and the regulation does not bite.

That is only true as long as the data stays genuinely invented, so the
generator is built to keep it that way.

## How the generator avoids touching real people

| Field | Choice | Why |
| --- | --- | --- |
| Email | `@example.com`, `@example.org`, `@example.net` | Reserved by IANA (RFC 2606) for documentation. These domains cannot receive mail, so no address can belong to anyone |
| Phone | `07700 900000`–`07700 900999` | The Ofcom range reserved for drama and fiction. Never allocated to a subscriber |
| Street | Invented street names, invented house numbers | Not taken from any address list |
| Postcode | Real **outward** code (e.g. `BD7`), generated **inward** code | An outward code is a public geographic identifier covering thousands of addresses, not personal data. The inward half is generated, so a full postcode will usually not exist and will not resolve to a household |
| Name | Common forenames and surnames combined at random | A combination may coincide with a real person's name. Nothing else in the record relates to them: the address, contact details and donation history are invented, so no real individual is identifiable |

## Special category data

None is generated. There is no health, religious, political or biometric data
anywhere in the dataset.

One field needs explaining. `ground_truth.csv` carries `name_origin_group`,
which records which naming convention a **fictional** record was drawn from. It
exists for one purpose: to measure whether the matching model performs equally
well across naming conventions, which string-similarity methods often do not.

- It is an attribute of an invented record, not ethnicity data about anyone.
- It is **never** a model feature. It appears only in ground truth and in the
  fairness report in `evaluate.py`.
- Measuring a fairness gap requires knowing the groups. Leaving the field out
  would not make the model fairer, only make the gap invisible.

## The rules this project works under

1. **Synthetic data only.** Real donor records are never loaded into this
   project, on any machine, at any point, however they are offered.
2. **No scraping.** No donor lists, no public fundraising pages, no sampling
   from a real CRM to "make it realistic".
3. **Nothing is sent to a donor.** The drafting component writes text and stops.
   There is no mail transport configured and no real address to send to.
4. **LLM calls carry synthetic records only.** No real personal data ever
   reaches a model API.

## If this were ever run on real data

That would be a different project with different obligations, and not a
decision for whoever is holding the laptop. It would need, at minimum:

- A named controller (the charity) and a written processor agreement
- A lawful basis for the processing, and a check against the purpose the data
  was originally collected for
- A Data Protection Impact Assessment, since this is automated processing of
  financial data at scale
- A retention and deletion schedule
- The charity's own sign-off on the human review step

Nothing in this repository should be read as an assessment that any of those
are in place.

## Not tax advice

This tool identifies donations that **may** be eligible for Gift Aid, for a
person to check. It does not determine eligibility, give tax advice, or produce
a submission to HMRC. Rules are implemented from published HMRC guidance by a
student, not by a tax professional. A charity acting on this output should have
its finance lead verify every claim.
