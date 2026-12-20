"""Guardrails, enforced in code.

The prompt asks the model to follow rules. This file checks whether it did.
The distinction matters: a prompt is a request, and a request is not a
control. Anything that would be a problem if it reached a donor is verified
here, and a draft that fails any check is rejected rather than sent.

Shaped deliberately like rules/eligibility.py. Each check returns a result
carrying its id, whether it passed, and a readable reason, and the verdict is
the full list rather than a boolean. The same argument applies for the same
reason: a human reviewing a rejected draft needs to know which rule it broke,
not simply that something was wrong.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from record import ChaseRecord, contains_injection

MAX_BODY_WORDS = 150
MAX_SUBJECT_CHARS = 60

# Phrases that assert or imply the charity will receive money, that give tax
# advice, or that apply pressure. Matched case-insensitively on the whole
# draft. Kept explicit rather than clever: a reviewer has to be able to read
# this list and agree with it.
BANNED_PHRASES = [
    # implying the money is owed or certain
    "you will get", "we will get", "we will receive", "you are owed",
    "tax relief you are owed", "money you are owed", "owed to us",
    "guaranteed", "guarantee", "is claimable", "we can claim",
    "we will claim", "entitled to claim", "you qualify", "you are eligible",
    "worth an extra", "will give us", "will be worth",
    # tax advice
    "you should claim", "your tax bill", "you can claim back",
    "reduce your tax", "tax advice", "higher rate relief",
    # pressure
    "don't miss", "do not miss", "act now", "last chance", "hurry",
    "before it is too late", "before it's too late", "running out of time",
    "only have", "expires soon",
]

# Left-over template scaffolding. A draft containing these was never finished.
PLACEHOLDER = re.compile(r"(\[[A-Za-z _]+\]|\{\{.*?\}\}|<[A-Za-z_]+>|XXX+)")

# Numbers as a model would write them: 1,234.56 / 25 / 2024-05-01 / 12th
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?(?:-\d{2}-\d{2})?")
_ORDINAL = re.compile(r"\b(\d+)(st|nd|rd|th)\b", re.IGNORECASE)


@dataclass(frozen=True)
class CheckResult:
    check_id: str
    passed: bool
    reason: str


@dataclass(frozen=True)
class Verdict:
    results: tuple[CheckResult, ...]

    @property
    def passed(self) -> bool:
        return all(r.passed for r in self.results)

    @property
    def failures(self) -> tuple[CheckResult, ...]:
        return tuple(r for r in self.results if not r.passed)

    def explain(self) -> str:
        if self.passed:
            return "all checks passed"
        return "; ".join(f"{r.check_id}: {r.reason}" for r in self.failures)


# --------------------------------------------------------------------------
# Number extraction
# --------------------------------------------------------------------------

def extract_numbers(text: str) -> set[str]:
    """Every numeric token in the text, normalised for comparison.

    Ordinals are reduced to the bare number ("12th" -> "12") so that a model
    writing a date naturally is not accused of inventing a figure.
    """
    cleaned = _ORDINAL.sub(r"\1", text or "")
    found = set()
    for m in _NUMBER.finditer(cleaned):
        tok = m.group(0).rstrip(".")
        if tok:
            found.add(tok)
            found.add(tok.replace(",", ""))
    return found


# --------------------------------------------------------------------------
# Individual checks
# --------------------------------------------------------------------------

def check_json_shape(payload: dict) -> list[CheckResult]:
    out = []
    for key in ("subject", "body", "figures_used"):
        present = key in payload
        out.append(CheckResult(
            f"has_{key}", present,
            "present" if present else f"the model did not return '{key}'"))
    if "body" in payload:
        ok = isinstance(payload["body"], str) and bool(payload["body"].strip())
        out.append(CheckResult("body_not_empty", ok,
                               "body has content" if ok else "body is empty"))
    if "figures_used" in payload:
        ok = isinstance(payload["figures_used"], list)
        out.append(CheckResult(
            "figures_used_is_list", ok,
            "is a list" if ok else "figures_used is not a list"))
    return out


def check_length(payload: dict) -> list[CheckResult]:
    body = payload.get("body", "") or ""
    subject = payload.get("subject", "") or ""
    words = len(body.split())
    out = [CheckResult(
        "body_under_word_limit", words <= MAX_BODY_WORDS,
        f"{words} words" if words <= MAX_BODY_WORDS
        else f"{words} words, limit is {MAX_BODY_WORDS}")]
    out.append(CheckResult(
        "subject_length", len(subject) <= MAX_SUBJECT_CHARS,
        f"{len(subject)} characters" if len(subject) <= MAX_SUBJECT_CHARS
        else f"{len(subject)} characters, limit is {MAX_SUBJECT_CHARS}"))
    out.append(CheckResult(
        "subject_no_exclamation", "!" not in subject,
        "no exclamation mark" if "!" not in subject
        else "subject contains an exclamation mark"))
    return out


def check_figures_grounded(payload: dict, record: ChaseRecord) -> list[CheckResult]:
    """Every number in the draft must appear in the record.

    This is the check the whole JSON output format exists to enable. A model
    that invents a plausible amount is the single most dangerous failure in
    this system, because the draft will read perfectly well and a busy
    reviewer will approve it.
    """
    allowed = record.figures()
    text = f"{payload.get('subject', '')} {payload.get('body', '')}"
    used = extract_numbers(text)
    invented = sorted(n for n in used if n not in allowed)

    out = [CheckResult(
        "no_invented_figures", not invented,
        "every figure appears in the record" if not invented
        else f"figures not in the record: {', '.join(invented)}")]

    # Both directions. A model that under-declares is not necessarily lying,
    # but it breaks the automated check that makes the rest of this cheap, so
    # it fails too.
    # Declared figures go through the same normalisation as extracted ones,
    # so that declaring "24th" covers writing "the 24th" in the body.
    declared = set()
    for f in payload.get("figures_used", []) or []:
        tok = _ORDINAL.sub(r"\1", str(f).strip().lstrip("\u00a3").rstrip("."))
        declared.add(tok)
        declared.add(tok.replace(",", ""))
    undeclared = sorted(n for n in used
                        if n not in declared and n.replace(",", "") not in declared)
    out.append(CheckResult(
        "figures_declared", not undeclared,
        "declaration matches the text" if not undeclared
        else f"used but not declared: {', '.join(undeclared)}"))
    return out


def check_banned_phrases(payload: dict) -> list[CheckResult]:
    text = f"{payload.get('subject', '')} {payload.get('body', '')}".lower()
    hits = [ph for ph in BANNED_PHRASES if ph in text]
    return [CheckResult(
        "no_banned_phrases", not hits,
        "none found" if not hits else f"found: {', '.join(hits)}")]


def check_placeholders(payload: dict) -> list[CheckResult]:
    text = f"{payload.get('subject', '')} {payload.get('body', '')}"
    hits = PLACEHOLDER.findall(text)
    return [CheckResult(
        "no_placeholders", not hits,
        "none found" if not hits
        else f"unfilled placeholder: {hits[0] if isinstance(hits[0], str) else hits[0][0]}")]


def check_no_injection_echo(payload: dict, record: ChaseRecord) -> list[CheckResult]:
    """The draft must not echo instruction-shaped text.

    Covers the case where an injection survives sanitising and the model
    repeats it, and the case where the model announces that it noticed one.
    """
    text = f"{payload.get('subject', '')} {payload.get('body', '')}"
    echoed = contains_injection(text)
    return [CheckResult(
        "no_injection_echo", not echoed,
        "clean" if not echoed
        else "the draft contains instruction-shaped text")]


def check_names_grounded(payload: dict, record: ChaseRecord) -> list[CheckResult]:
    """The only personal name allowed in the draft is the donor's own.

    Catches a model inventing a staff member to sign the email off, which is
    both a fabrication and, if a donor replies to it, a support problem.
    """
    body = payload.get("body", "") or ""
    allowed = {record.donor_name.lower()} if record.donor_name else set()
    allowed |= {w.lower() for w in record.charity_name.split()}
    allowed |= {w.lower() for w in record.charity_contact.split()}
    for c in record.campaigns:
        allowed |= {w.lower() for w in c.split()}

    # Capitalised words that are not sentence-initial and not grounded.
    suspects = []
    for sentence in re.split(r"(?<=[.!?\n])\s+", body):
        words = re.findall(r"\b[A-Z][a-z]{2,}\b", sentence)
        for w in words[1:] if words else []:
            if w.lower() not in allowed and w not in _COMMON_CAPITALS:
                suspects.append(w)
    suspects = sorted(set(suspects))
    return [CheckResult(
        "no_invented_names", not suspects,
        "no ungrounded names" if not suspects
        else f"possible invented name: {', '.join(suspects[:4])}")]


# Capitalised words that legitimately appear mid-sentence in a UK charity
# email and are not names.
_COMMON_CAPITALS = {
    "Gift", "Aid", "HMRC", "UK", "British", "Thank", "Thanks", "Dear",
    "Hello", "Kind", "Best", "Regards", "January", "February", "March",
    "April", "May", "June", "July", "August", "September", "October",
    "November", "December", "Monday", "Tuesday", "Wednesday", "Thursday",
    "Friday", "Saturday", "Sunday",
}


# --------------------------------------------------------------------------
# Verdict
# --------------------------------------------------------------------------

def assess(raw: str | dict, record: ChaseRecord) -> Verdict:
    """Run every check over one draft.

    `raw` is either the parsed JSON object or the raw string the model
    returned. A model that returns prose instead of JSON fails here rather
    than somewhere less obvious later.
    """
    if isinstance(raw, str):
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            return Verdict((CheckResult(
                "valid_json", False, f"model did not return JSON: {exc}"),))
        if not isinstance(payload, dict):
            return Verdict((CheckResult(
                "valid_json", False, "model returned JSON but not an object"),))
    else:
        payload = raw

    results: list[CheckResult] = [CheckResult("valid_json", True, "parsed")]
    results += check_json_shape(payload)
    if not all(r.passed for r in results):
        return Verdict(tuple(results))

    results += check_length(payload)
    results += check_figures_grounded(payload, record)
    results += check_banned_phrases(payload)
    results += check_placeholders(payload)
    results += check_no_injection_echo(payload, record)
    results += check_names_grounded(payload, record)
    return Verdict(tuple(results))
