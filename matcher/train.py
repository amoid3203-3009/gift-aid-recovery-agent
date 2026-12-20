"""Steps 4 and 5: the classifier, the threshold, and the three-way split.

Run:  python matcher/train.py

Ordering of the argument, which matters more than the scores:

1. Logistic regression first. Not because it wins, but because its
   coefficients are readable. In a domain where a finance officer may have to
   justify a claim to HMRC, "the postcode matched exactly and the house
   number agreed" is an answer; "the ensemble said 0.91" is not.

2. Gradient boosting second, and only kept if the gain is real. Choosing the
   simpler model on evidence is a better signal than two more points of F1.

3. No neural network. Fifteen tabular features will not reward one, it would
   take longer to train and be harder to explain. Having considered it and
   declined, for stated reasons, is worth more than having used it.

Splitting is by PERSON, not by pair or by donation. One person can hold
several donations that all point at the same declaration, so splitting any
finer would put near-identical rows either side of the boundary and report a
score that is partly memorisation.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.metrics import average_precision_score, precision_recall_curve
from sklearn.preprocessing import StandardScaler

from blocking import candidate_pairs
from dataset import OUT, load
from features import FEATURE_NAMES, build

SEED = 20261220
OUTDIR = Path(__file__).resolve().parent / "out"

TARGET_PRECISION = 0.98   # the auto-match bar
LOW_THRESHOLD_PRECISION = 0.50  # below this a pair is treated as no match


# --------------------------------------------------------------------------
# Splitting
# --------------------------------------------------------------------------

def person_split(pair_list, donation_person, seed=SEED):
    """Split pair rows into train / validation / test by person, 60/20/20.

    Validation exists so the threshold is chosen on data the model was not
    fitted on, and the test set stays untouched until the threshold is fixed.
    Tuning a threshold on the test set and then quoting that precision is one
    of the easiest ways to publish a number that will not reproduce.
    """
    people = sorted({donation_person[d] for d, _ in pair_list})
    rng = np.random.default_rng(seed)
    rng.shuffle(people)
    n = len(people)
    train = set(people[: int(0.60 * n)])
    val = set(people[int(0.60 * n): int(0.80 * n)])

    idx_tr, idx_va, idx_te = [], [], []
    for i, (don_id, _) in enumerate(pair_list):
        p = donation_person[don_id]
        (idx_tr if p in train else idx_va if p in val else idx_te).append(i)
    return np.array(idx_tr), np.array(idx_va), np.array(idx_te)


# --------------------------------------------------------------------------
# Metrics
# --------------------------------------------------------------------------

def at_threshold(y, scores, t) -> dict:
    pred = scores >= t
    tp = int((pred & (y == 1)).sum())
    fp = int((pred & (y == 0)).sum())
    fn = int((~pred & (y == 1)).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"threshold": float(t), "tp": tp, "fp": fp, "fn": fn,
            "precision": precision, "recall": recall, "f1": f1}


def threshold_for_precision(y, scores, target) -> float:
    """Lowest threshold whose precision reaches target.

    Lowest, not highest: among thresholds that clear the precision bar, the
    lowest one keeps the most recall. Walking down from 1.0 and stopping at
    the first that clears it would throw away recall for nothing.
    """
    precision, recall, thresholds = precision_recall_curve(y, scores)
    ok = np.where(precision[:-1] >= target)[0]
    if len(ok) == 0:
        return 1.0
    return float(thresholds[ok[np.argmax(recall[:-1][ok])]])


def report_model(name, y, scores, threshold=0.5) -> dict:
    ap = average_precision_score(y, scores)
    m = at_threshold(y, scores, threshold)
    print(f"\n  {name}")
    print(f"    average precision (PR-AUC)  {ap:.4f}")
    print(f"    at threshold {threshold:.3f}:")
    print(f"      precision {m['precision']:.4f}   recall {m['recall']:.4f}"
          f"   F1 {m['f1']:.4f}")
    print(f"      tp {m['tp']:,}   fp {m['fp']:,}   fn {m['fn']:,}")
    return {"average_precision": ap, **m}


def calibration(y, scores, bins=10) -> list[dict]:
    """Does a score of 0.8 mean right about 80% of the time?

    A confidence number shown to a user has to mean something, or the review
    queue cannot be prioritised by it.
    """
    edges = np.linspace(0, 1, bins + 1)
    rows = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        sel = (scores >= lo) & (scores < hi if hi < 1 else scores <= 1.0)
        if not sel.any():
            continue
        rows.append({
            "bin": f"{lo:.1f}-{hi:.1f}",
            "n": int(sel.sum()),
            "mean_score": float(scores[sel].mean()),
            "actual": float(y[sel].mean()),
        })
    return rows


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main() -> None:
    OUTDIR.mkdir(exist_ok=True)

    donations, declarations, truth = load()
    donation_person = {
        r["donation_id"]: r["true_person_id"]
        for r in csv.DictReader(open(OUT / "ground_truth.csv"))
    }

    print("building candidate pairs and features")
    pairs = candidate_pairs(donations, declarations)
    X, y, pair_list = build(donations, declarations, pairs, truth)
    print(f"  {X.shape[0]:,} rows, {X.shape[1]} features, "
          f"{int(y.sum()):,} positives ({y.mean():.4%})")

    tr, va, te = person_split(pair_list, donation_person)
    print(f"  split by person: train {len(tr):,}  val {len(va):,}  test {len(te):,}")
    print(f"  positives:       train {int(y[tr].sum()):,}  "
          f"val {int(y[va].sum()):,}  test {int(y[te].sum()):,}")

    # ---- model 1: logistic regression --------------------------------
    print("\n" + "=" * 68)
    print("MODEL 1  logistic regression")
    print("=" * 68)

    # Fitted twice, on purpose.
    #
    # The bare model is what the coefficients are read from: it is a plain
    # logistic regression on standardised features, so the numbers are
    # comparable with each other.
    #
    # The calibrated model is what actually scores pairs. class_weight
    # "balanced" is needed to learn anything useful at 158:1, but it makes the
    # model behave as though matches were half the data, so its raw outputs
    # are not probabilities. Before calibration this model put a mean score of
    # 0.86 on a bucket of pairs that were 5% matches. A confidence number that
    # wrong cannot be used to sort a review queue, and showing it to a user
    # would be a lie. Isotonic regression, cross-fitted inside the training
    # set, maps the scores back onto observed frequencies without touching the
    # ranking, so PR-AUC is unchanged and the numbers now mean something.
    scaler = StandardScaler().fit(X[tr])
    lr = LogisticRegression(
        class_weight="balanced", max_iter=2000, random_state=SEED,
    ).fit(scaler.transform(X[tr]), y[tr])

    lr_cal = CalibratedClassifierCV(
        make_pipeline(
            StandardScaler(),
            LogisticRegression(class_weight="balanced", max_iter=2000,
                               random_state=SEED),
        ),
        method="isotonic", cv=5,
    ).fit(X[tr], y[tr])

    lr_val = lr_cal.predict_proba(X[va])[:, 1]
    lr_test = lr_cal.predict_proba(X[te])[:, 1]

    lr_val_raw = lr.predict_proba(scaler.transform(X[va]))[:, 1]

    print("\n  coefficients (standardised, so comparable to each other)")
    order = np.argsort(-np.abs(lr.coef_[0]))
    for j in order:
        print(f"    {FEATURE_NAMES[j]:34} {lr.coef_[0][j]:>+8.3f}")

    lr_stats = report_model("validation", y[va], lr_val)

    # ---- model 2: gradient boosting ----------------------------------
    print("\n" + "=" * 68)
    print("MODEL 2  histogram gradient boosting")
    print("=" * 68)

    gb_base = HistGradientBoostingClassifier(
        max_iter=300, learning_rate=0.1, max_leaf_nodes=31,
        class_weight="balanced", random_state=SEED, early_stopping=True,
        validation_fraction=0.15,
    )
    gb = CalibratedClassifierCV(gb_base, method="isotonic", cv=5).fit(X[tr], y[tr])

    gb_val = gb.predict_proba(X[va])[:, 1]
    gb_test = gb.predict_proba(X[te])[:, 1]
    gb_stats = report_model("validation", y[va], gb_val)

    # ---- choose -------------------------------------------------------
    print("\n" + "=" * 68)
    print("CHOICE")
    print("=" * 68)
    gain = gb_stats["average_precision"] - lr_stats["average_precision"]
    print(f"  logistic regression  PR-AUC {lr_stats['average_precision']:.4f}")
    print(f"  gradient boosting    PR-AUC {gb_stats['average_precision']:.4f}")
    print(f"  gain from the more complex model  {gain:+.4f}")

    if gain < 0.01:
        chosen, val_scores, test_scores = "logistic regression", lr_val, lr_test
        print("\n  Gain is under 1 point. Shipping logistic regression: it is")
        print("  explainable to a finance officer and the evidence does not")
        print("  justify the more complex model.")
    else:
        chosen, val_scores, test_scores = "gradient boosting", gb_val, gb_test
        print(f"\n  Gain is material. Shipping gradient boosting.")
        print("  Logistic regression coefficients are kept above as the")
        print("  explanation of which signals matter.")

    # ---- thresholds, on validation only --------------------------------
    print("\n" + "=" * 68)
    print("THRESHOLDS  chosen on validation, applied to test")
    print("=" * 68)

    high = threshold_for_precision(y[va], val_scores, TARGET_PRECISION)
    low = threshold_for_precision(y[va], val_scores, LOW_THRESHOLD_PRECISION)
    print(f"  model: {chosen}")
    print(f"  high threshold (precision >= {TARGET_PRECISION:.2f})  {high:.4f}")
    print(f"  low threshold  (precision >= {LOW_THRESHOLD_PRECISION:.2f})  {low:.4f}")

    v = at_threshold(y[va], val_scores, high)
    print(f"\n  on validation at the high threshold:")
    print(f"    precision {v['precision']:.4f}   recall {v['recall']:.4f}")

    print("\n  HELD-OUT TEST SET (first and only use)")
    t_high = at_threshold(y[te], test_scores, high)
    print(f"    precision {t_high['precision']:.4f}   recall {t_high['recall']:.4f}"
          f"   F1 {t_high['f1']:.4f}")
    print(f"    tp {t_high['tp']:,}   fp {t_high['fp']:,}   fn {t_high['fn']:,}")
    print(f"    PR-AUC {average_precision_score(y[te], test_scores):.4f}")

    # ---- three-way split -----------------------------------------------
    print("\n" + "=" * 68)
    print("THREE-WAY OUTPUT  on the test set")
    print("=" * 68)
    auto = test_scores >= high
    review = (test_scores >= low) & (test_scores < high)
    nomatch = test_scores < low

    for label, sel in (("auto-match", auto), ("review queue", review),
                       ("no match", nomatch)):
        n = int(sel.sum())
        pos = int(y[te][sel].sum())
        print(f"  {label:14} pairs {n:>8,}   true matches in it {pos:>6,}"
              f"   ({pos / n:.1%} of the bucket)" if n else
              f"  {label:14} pairs {n:>8,}")

    missed = int((y[te] == 1).sum() - y[te][auto].sum() - y[te][review].sum())
    print(f"\n  true matches below the low threshold (lost entirely) {missed:,}")
    print(f"  review queue is {int(review.sum()):,} pairs, "
          f"{int(review.sum()) / max(int(auto.sum()), 1):.1%} the size of auto-match")

    # ---- calibration ----------------------------------------------------
    print("\n" + "=" * 68)
    print("CALIBRATION  test set")
    print("=" * 68)
    print("  before calibration, on validation (what the raw model claimed)")
    print(f"  {'bin':12} {'n':>9} {'mean score':>11} {'actual':>9} {'gap':>8}")
    for r in calibration(y[va], lr_val_raw):
        print(f"  {r['bin']:12} {r['n']:>9,} {r['mean_score']:>11.3f} "
              f"{r['actual']:>9.3f} {r['actual'] - r['mean_score']:>+8.3f}")

    print("\n  after calibration, on the held-out test set")
    print(f"  {'bin':12} {'n':>9} {'mean score':>11} {'actual':>9} {'gap':>8}")
    for r in calibration(y[te], test_scores):
        print(f"  {r['bin']:12} {r['n']:>9,} {r['mean_score']:>11.3f} "
              f"{r['actual']:>9.3f} {r['actual'] - r['mean_score']:>+8.3f}")

    # ---- save ------------------------------------------------------------
    result = {
        "seed": SEED,
        "chosen_model": chosen,
        "logistic_regression": lr_stats,
        "gradient_boosting": gb_stats,
        "coefficients": {
            FEATURE_NAMES[j]: float(lr.coef_[0][j])
            for j in range(len(FEATURE_NAMES))
        },
        "high_threshold": high,
        "low_threshold": low,
        "test": t_high,
        "test_pr_auc": float(average_precision_score(y[te], test_scores)),
        "buckets": {
            "auto_match": int(auto.sum()),
            "review_queue": int(review.sum()),
            "no_match": int(nomatch.sum()),
        },
        "calibration": calibration(y[te], test_scores),
    }
    (OUTDIR / "metrics.json").write_text(json.dumps(result, indent=2))

    # Scored pairs for Phase 4 and the fairness evaluation.
    with open(OUTDIR / "scored_pairs.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["donation_id", "declaration_id", "score", "bucket",
                    "is_true_match", "split"])
        split_of = {}
        for name, idx in (("train", tr), ("val", va), ("test", te)):
            for i in idx:
                split_of[i] = name
        all_scores = np.empty(len(pair_list))
        all_scores[tr] = (lr_cal.predict_proba(X[tr])[:, 1]
                          if chosen == "logistic regression"
                          else gb.predict_proba(X[tr])[:, 1])
        all_scores[va] = val_scores
        all_scores[te] = test_scores
        for i, (don_id, decl_id) in enumerate(pair_list):
            s = all_scores[i]
            bucket = "auto" if s >= high else "review" if s >= low else "none"
            w.writerow([don_id, decl_id, f"{s:.6f}", bucket, int(y[i]),
                        split_of[i]])

    print(f"\nwrote {OUTDIR / 'metrics.json'}")
    print(f"wrote {OUTDIR / 'scored_pairs.csv'}")


if __name__ == "__main__":
    main()
