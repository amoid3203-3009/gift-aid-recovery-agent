"""The LLM drafter.

One job: write the email asking a donor for a missing Gift Aid declaration.
Nothing else in this system uses a language model, and resisting the urge to
put one on the rest of it is the point.

What the model gets: a ChaseRecord, rendered into a delimited block. No
database access, no tools, no free-text dump of the CRM, no eligibility
figures.

What happens to what it returns: every draft goes through guardrails.assess
before it is allowed anywhere near a human reviewer, and a draft that fails
any check is rejected rather than repaired. There is deliberately no retry
loop. A retry that feeds the violation back would raise the pass rate and
destroy the measurement, and the pass rate is the thing worth knowing.

Run:  python drafting/draft.py --limit 5
Needs ANTHROPIC_API_KEY in the environment or in a .env file at the repo root.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

from guardrails import assess
from record import ChaseRecord, build_records

HERE = Path(__file__).resolve().parent
PROMPTS = HERE / "prompts"
CACHE = HERE / "out" / "cache"
DRAFTS = HERE / "out" / "drafts"

PROMPT_VERSION = "v1_chase"

# Consistency, not creativity. The same record should produce much the same
# email tomorrow, or the comparison against the template means nothing.
TEMPERATURE = 0.3

# Capped, always. A runaway generation on a 150 word email is a bug, and an
# uncapped one billed per token is an expensive bug.
MAX_TOKENS = 900

# Sonnet is the default because the drafts are read by donors and the quality
# difference shows. Haiku is roughly a quarter of the cost and is a
# reasonable swap when generating hundreds of drafts for evaluation rather
# than for sending.
MODEL = "claude-sonnet-5-5"


def load_env() -> None:
    """Read a .env at the repo root, without adding a dependency."""
    env = HERE.parent / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_prompt(version: str = PROMPT_VERSION) -> tuple[str, str]:
    """Split a prompt file into its system and user halves.

    Prompts live in files and are versioned, so that when one changes it is
    always possible to say which version produced which draft. Every draft
    written out records its prompt version.
    """
    text = (PROMPTS / f"{version}.md").read_text(encoding="utf-8")
    try:
        system = text.split("## SYSTEM", 1)[1].split("## USER", 1)[0]
        user = text.split("## USER", 1)[1]
    except IndexError as exc:
        raise ValueError(
            f"{version}.md must contain '## SYSTEM' and '## USER'") from exc
    return system.strip().strip("-").strip(), user.strip()


def cache_key(record: ChaseRecord, version: str, model: str) -> str:
    blob = json.dumps({
        "record": record.to_dict(), "version": version,
        "model": model, "temperature": TEMPERATURE,
    }, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:24]


def extract_json(text: str) -> str:
    """Pull the JSON object out of a reply that may be wrapped in a fence."""
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fenced:
        return fenced.group(1)
    brace = re.search(r"\{.*\}", text, re.S)
    return brace.group(0) if brace else text


def generate(record: ChaseRecord, client, *, version: str = PROMPT_VERSION,
             model: str = MODEL, use_cache: bool = True) -> dict:
    """One draft. Returns the parsed payload plus provenance."""
    CACHE.mkdir(parents=True, exist_ok=True)
    key = cache_key(record, version, model)
    cached = CACHE / f"{key}.json"
    if use_cache and cached.exists():
        out = json.loads(cached.read_text())
        out["_cached"] = True
        return out

    system, user_template = load_prompt(version)
    user = user_template.replace("{record_block}", record.as_prompt_block())

    reply = client.messages.create(
        model=model,
        max_tokens=MAX_TOKENS,
        temperature=TEMPERATURE,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    raw = "".join(block.text for block in reply.content
                  if getattr(block, "type", "") == "text")

    try:
        payload = json.loads(extract_json(raw))
    except json.JSONDecodeError:
        payload = {"_unparseable": raw}

    payload["_source"] = f"llm:{model}:{version}"
    payload["_prompt_version"] = version
    payload["_cached"] = False
    cached.write_text(json.dumps(payload, indent=2))
    return payload


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--version", default=PROMPT_VERSION)
    ap.add_argument("--no-cache", action="store_true")
    args = ap.parse_args()

    load_env()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("No ANTHROPIC_API_KEY found.\n"
              "Put it in a .env file at the repo root (see .env.example),\n"
              "or export it in your shell. Nothing else in this project\n"
              "needs it: data, rules, matcher and the mail-merge baseline\n"
              "all run without an API key.")
        sys.exit(1)

    try:
        import anthropic
    except ImportError:
        print("pip install anthropic")
        sys.exit(1)

    client = anthropic.Anthropic()
    DRAFTS.mkdir(parents=True, exist_ok=True)

    records = build_records(limit=args.limit)
    passed = 0
    for i, rec in enumerate(records, 1):
        payload = generate(rec, client, version=args.version,
                           model=args.model, use_cache=not args.no_cache)
        verdict = assess(payload, rec)
        passed += verdict.passed

        tag = "PASS" if verdict.passed else "REJECTED"
        cached = " (cached)" if payload.get("_cached") else ""
        print(f"\n[{i}/{len(records)}] {tag}{cached}  "
              f"{rec.donor_name or '(no name)'}")
        if not verdict.passed:
            print(f"  {verdict.explain()}")
        else:
            print(f"  Subject: {payload.get('subject', '')}")
            for line in (payload.get("body", "") or "").split("\n"):
                print(f"  {line}")

        (DRAFTS / f"{rec.donor_name or 'anon'}_{i:04d}.json").write_text(
            json.dumps({
                "record": rec.to_dict(),
                "draft": payload,
                "passed": verdict.passed,
                "failures": [r.check_id for r in verdict.failures],
            }, indent=2))

    print(f"\n{passed}/{len(records)} drafts passed the guardrails")


if __name__ == "__main__":
    main()
