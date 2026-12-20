"""The non-LLM baseline: a plain mail-merge template.

This exists to answer a question most AI projects never ask of themselves:
is the language model actually earning its place?

It is written to be a fair control, not a straw man. It is personalised with
the same facts, it varies its opening by giving history, it passes exactly
the same guardrails, and it is the sort of template a competent fundraiser
would write in an afternoon. If the LLM cannot clearly beat this, the honest
conclusion is to ship this instead: it is free, instant, fully deterministic
and cannot hallucinate.

Run:  python drafting/mailmerge.py
"""

from __future__ import annotations

from record import ChaseRecord, build_records

VERSION = "mailmerge_v1"


def _greeting(rec: ChaseRecord) -> str:
    return f"Hello {rec.donor_name}," if rec.donor_name else "Hello,"


def _opening(rec: ChaseRecord) -> str:
    """Varies with giving history, the way a real template would."""
    if rec.donation_count == 1:
        return f"Thank you for your donation to {rec.charity_name}."
    if rec.donation_count >= 5:
        return (f"Thank you for supporting {rec.charity_name} "
                f"{rec.donation_count} times.")
    return (f"Thank you for your {rec.donation_count} donations to "
            f"{rec.charity_name}.")


def _campaign_line(rec: ChaseRecord) -> str:
    if not rec.campaigns:
        return ""
    if len(rec.campaigns) == 1:
        return f" Your support for the {rec.campaigns[0]} made a real difference."
    return (f" Your support for the {rec.campaigns[0]} and the "
            f"{rec.campaigns[1]} made a real difference.")


def render(rec: ChaseRecord) -> dict:
    """Produce the same JSON shape the model is asked for."""
    body = (
        f"{_greeting(rec)}\n\n"
        f"{_opening(rec)}{_campaign_line(rec)}\n\n"
        f"We are writing to ask whether you would like to complete a Gift Aid "
        f"declaration. If you pay UK tax, a declaration lets us add "
        f"{rec.gift_aid_rate_percent} percent to future donations at no extra "
        f"cost to you. The form sets out the conditions.\n\n"
        f"If you would like one, reply to this email and "
        f"{rec.charity_contact} will send it to you.\n\n"
        f"With thanks"
    )
    figures = [str(rec.donation_count), rec.gift_aid_rate_percent]
    return {
        "subject": "A question about your support",
        "body": body,
        "figures_used": figures,
        "notes": "",
        "_source": VERSION,
    }


def main() -> None:
    from guardrails import assess

    records = build_records()
    print(f"{len(records):,} donors\n")

    failures = 0
    for rec in records:
        v = assess(render(rec), rec)
        if not v.passed:
            failures += 1
            if failures <= 5:
                print(f"  FAIL {rec.donor_name or '(no name)'}: {v.explain()}")

    print(f"guardrails: {len(records) - failures:,} of {len(records):,} pass")
    if failures:
        print(f"  {failures:,} failures")

    print("\nexample\n")
    d = render(records[0])
    print(f"  Subject: {d['subject']}\n")
    for line in d["body"].split("\n"):
        print(f"  {line}")


if __name__ == "__main__":
    main()
