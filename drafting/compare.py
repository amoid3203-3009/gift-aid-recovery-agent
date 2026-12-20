"""Does the language model actually beat a template?

Most AI projects never ask. This one does, blind.

    python drafting/compare.py prepare    # generate 40 drafts, shuffled
    ... rate them, ideally the next day ...
    python drafting/compare.py score      # unblind and report

`prepare` writes two files:

  ratings.md   the 40 drafts, shuffled, unlabelled, each with a blank
               scoring block. This is the file you fill in.
  key.json     which draft came from which system. Written separately so it
               is possible to rate without seeing the answers, and
               gitignored so a reader of the repo cannot be accused of
               having marked their own homework with the key open.

Rating the day after generating them is not a flourish. Rating drafts you
have just watched a model produce measures your memory of writing the
prompt, not the quality of the output.

If the model does not clearly win, the honest result is to say so in the
README and keep the template. A template is free, instant, deterministic and
cannot hallucinate, and those are real advantages that a small quality edge
does not automatically outweigh.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
from pathlib import Path

from guardrails import assess
from mailmerge import render as render_template
from record import build_records

HERE = Path(__file__).resolve().parent
OUTDIR = HERE / "out"
RATINGS = OUTDIR / "ratings.md"
KEY = OUTDIR / "key.json"

N_PER_SYSTEM = 20
SEED = 20261220

RUBRIC = """\
Score each draft 1 to 5 on each dimension. Write the number after the colon.

  warmth          Does it read like a person wrote it, or like a form letter?
  clarity         Would a donor understand what is being asked of them?
  personalisation Does it use this donor's history in a way that means
                  something, or just insert numbers?
  send_as_is      Would you send this without editing a word? 1 no, 5 yes.

Leave `notes` blank unless something stands out.
"""


def build_pool(limit: int = N_PER_SYSTEM):
    """Generate drafts from both systems over the same donors.

    The same donors deliberately, so the comparison is like for like rather
    than one system getting the easy records.
    """
    records = build_records(limit=limit)
    pool = []

    for rec in records:
        d = render_template(rec)
        pool.append({"system": "template", "donor": rec.donor_name,
                     "draft": d, "passed": assess(d, rec).passed})

    try:
        import anthropic
    except ImportError:
        print("The anthropic package is not installed, so only the template\n"
              "side can be generated. Install it and set ANTHROPIC_API_KEY,\n"
              "then run prepare again.")
        return pool, records

    from draft import generate, load_env
    load_env()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("No ANTHROPIC_API_KEY found, so only the template side can be\n"
              "generated. See .env.example.")
        return pool, records

    client = anthropic.Anthropic()
    for rec in records:
        d = generate(rec, client)
        pool.append({"system": "llm", "donor": rec.donor_name,
                     "draft": d, "passed": assess(d, rec).passed})
    return pool, records


def prepare() -> None:
    OUTDIR.mkdir(parents=True, exist_ok=True)
    pool, _ = build_pool()

    rng = random.Random(SEED)
    rng.shuffle(pool)

    lines = ["# Blind rating sheet", "", RUBRIC, "",
             f"{len(pool)} drafts, shuffled. Do not open key.json.", "", "---", ""]
    key = {}
    for i, item in enumerate(pool, 1):
        key[str(i)] = {"system": item["system"], "donor": item["donor"],
                       "passed_guardrails": item["passed"]}
        d = item["draft"]
        lines += [
            f"## Draft {i}", "",
            f"**Subject:** {d.get('subject', '')}", "",
            "```",
            (d.get("body", "") or "").strip(),
            "```", "",
            "    warmth:",
            "    clarity:",
            "    personalisation:",
            "    send_as_is:",
            "    notes:",
            "", "---", "",
        ]

    RATINGS.write_text("\n".join(lines), encoding="utf-8")
    KEY.write_text(json.dumps(key, indent=2), encoding="utf-8")

    counts = {}
    for item in pool:
        counts[item["system"]] = counts.get(item["system"], 0) + 1
    print(f"wrote {RATINGS}  ({len(pool)} drafts: "
          f"{', '.join(f'{k} {v}' for k, v in sorted(counts.items()))})")
    print(f"wrote {KEY}  (do not open it until you have rated)")
    print("\nRate them tomorrow, not today.")


DIMENSIONS = ("warmth", "clarity", "personalisation", "send_as_is")


def parse_ratings(text: str) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    current = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("## Draft "):
            current = stripped.removeprefix("## Draft ").strip()
            out[current] = {}
        elif current and ":" in stripped:
            field, _, value = stripped.partition(":")
            field = field.strip()
            value = value.strip()
            if field in DIMENSIONS and value:
                try:
                    out[current][field] = float(value)
                except ValueError:
                    pass
    return {k: v for k, v in out.items() if v}


def score() -> None:
    if not RATINGS.exists() or not KEY.exists():
        print("Run `python drafting/compare.py prepare` first.")
        sys.exit(1)

    ratings = parse_ratings(RATINGS.read_text(encoding="utf-8"))
    key = json.loads(KEY.read_text())

    if not ratings:
        print(f"No scores found in {RATINGS}. Fill in the numbers first.")
        sys.exit(1)

    by_system: dict[str, dict[str, list[float]]] = {}
    for draft_id, scores in ratings.items():
        system = key.get(draft_id, {}).get("system")
        if not system:
            continue
        bucket = by_system.setdefault(system, {d: [] for d in DIMENSIONS})
        for dim, value in scores.items():
            bucket[dim].append(value)

    rated = sum(len(v[DIMENSIONS[0]]) for v in by_system.values())
    print(f"{rated} of {len(key)} drafts rated\n")
    print(f"{'dimension':18} " + " ".join(f"{s:>12}" for s in sorted(by_system)))

    means: dict[str, dict[str, float]] = {}
    for dim in DIMENSIONS:
        row = f"{dim:18} "
        for system in sorted(by_system):
            vals = by_system[system][dim]
            m = sum(vals) / len(vals) if vals else 0.0
            means.setdefault(system, {})[dim] = m
            row += f"{m:>12.2f}"
        print(row)

    overall = {s: sum(d.values()) / len(d) for s, d in means.items()}
    print(f"\n{'overall':18} " +
          " ".join(f"{overall[s]:>12.2f}" for s in sorted(overall)))

    if "llm" in overall and "template" in overall:
        gap = overall["llm"] - overall["template"]
        print(f"\n  gap (llm minus template)  {gap:+.2f}")
        if gap < 0.5:
            print("\n  Under half a point. On this evidence the model does not")
            print("  clearly beat the template. The template is free, instant,")
            print("  deterministic and cannot hallucinate. Say so in the README")
            print("  and keep both.")
        else:
            print("\n  The model wins clearly enough to justify the cost, the")
            print("  latency and the guardrail machinery it needs.")

    passes = {}
    for draft_id, meta in key.items():
        passes.setdefault(meta["system"], []).append(meta["passed_guardrails"])
    print("\n  guardrail pass rate")
    for system in sorted(passes):
        v = passes[system]
        print(f"    {system:10} {sum(v)}/{len(v)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["prepare", "score"])
    args = ap.parse_args()
    (prepare if args.command == "prepare" else score)()


if __name__ == "__main__":
    main()
