#!/usr/bin/env python3
"""
Robust re-evaluation of the saved arms on the original 7-negative set (no new labels).

Why: with 43 positives / 7 negatives, a single pooled out-of-fold AUROC is dominated by
noise. A single pooled AUROC must be compared with the SAME pipeline run on shuffled labels
(permutation null) rather than with 0.5.

For every arm we report:
  * AUROC / MCC averaged over R repeated grouped-CV splits (different shuffles)
  * 95% bootstrap CI (resampling pairs; for CV arms the repeated-CV OOF scores are resampled)
  * permutation null: the SAME pipeline on label-shuffled data -> null mean and one-sided p

Reads  ad-combo-explorer/public/data/pair_evaluations.json (team's saved LLM verdicts).
Writes data/robust_eval.json and prints a table.  Usage: python robust_eval.py [--repeats 50 --perms 200]
"""
from __future__ import annotations

import argparse
import json
import warnings
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import matthews_corrcoef, roc_auc_score
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.preprocessing import StandardScaler

warnings.filterwarnings("ignore")


def pos_prob(v: dict) -> float:
    return v["confidence"] if v["label"] == "Positive" else 1.0 - v["confidence"]


def cv_oof(X, y, g, seed, k=5):
    oof = np.zeros(len(y))
    pred = np.zeros(len(y), dtype=int)
    for tr, te in StratifiedGroupKFold(k, shuffle=True, random_state=seed).split(X, y, g):
        if len(set(y[tr])) < 2:
            pred[te] = int(round(y[tr].mean()))
            oof[te] = pred[te]
            continue
        sc = StandardScaler().fit(X[tr])
        clf = LogisticRegression(C=0.5, class_weight="balanced", max_iter=1000)
        clf.fit(sc.transform(X[tr]), y[tr])
        oof[te] = clf.predict_proba(sc.transform(X[te]))[:, 1]
        pred[te] = clf.predict(sc.transform(X[te]))
    return oof, pred


def auc(y, s):
    return roc_auc_score(y, s) if len(set(y)) == 2 else 0.5


def eval_cv_arm(X, y, g, repeats, perms, rng):
    aucs, mccs, oofs = [], [], []
    for r in range(repeats):
        o, p = cv_oof(X, y, g, r)
        aucs.append(auc(y, o))
        mccs.append(matthews_corrcoef(y, p))
        oofs.append(o)
    mean_oof = np.mean(oofs, axis=0)
    null = []
    for _ in range(perms):
        yp = rng.permutation(y)
        o, _ = cv_oof(X, yp, g, int(rng.integers(1_000_000)))
        null.append(auc(yp, o))
    boots = []
    for _ in range(1000):
        i = rng.integers(0, len(y), len(y))
        if len(set(y[i])) == 2:
            boots.append(roc_auc_score(y[i], mean_oof[i]))
    obs = float(np.mean(aucs))
    return {
        "auroc_mean": round(obs, 3),
        "auroc_ci95": [round(float(v), 3) for v in np.percentile(boots, [2.5, 97.5])],
        "mcc_mean": round(float(np.mean(mccs)), 3),
        "null_auroc_mean": round(float(np.mean(null)), 3),
        "p_vs_null": round(float((np.sum(np.array(null) >= obs) + 1) / (len(null) + 1)), 3),
        "p_below_null": round(float((np.sum(np.array(null) <= obs) + 1) / (len(null) + 1)), 3),
    }


def eval_score_arm(s, pred, y, perms, rng):
    obs = auc(y, s)
    null = [auc(yp, s) for yp in (rng.permutation(y) for _ in range(perms * 5))]
    boots = []
    for _ in range(2000):
        i = rng.integers(0, len(y), len(y))
        if len(set(y[i])) == 2:
            boots.append(roc_auc_score(y[i], s[i]))
    return {
        "auroc_mean": round(float(obs), 3),
        "auroc_ci95": [round(float(v), 3) for v in np.percentile(boots, [2.5, 97.5])],
        "mcc_mean": round(float(matthews_corrcoef(y, pred)), 3),
        "null_auroc_mean": round(float(np.mean(null)), 3),
        "p_vs_null": round(float((np.sum(np.array(null) >= obs) + 1) / (len(null) + 1)), 3),
        "p_below_null": round(float((np.sum(np.array(null) <= obs) + 1) / (len(null) + 1)), 3),
    }


def raw_feature_tests(X, names, y, rng, perms=5000):
    """Model-free test: two-sided permutation p for each feature's own AUROC vs labels.
    This is the primary signal test. The CV AUROC above is NOT interpretable below ~0.5:
    when a feature has ~no association, leave-fold-out CV pushes AUROC to ~0.36 on average
    (verified by label shuffling conditional on raw AUROC in [0.45, 0.55]), so a CV AUROC of
    0.2-0.3 is the expected 'no signal' outcome here, not evidence of an inverted signal."""
    out = {}
    for j, nm in enumerate(names):
        obs = auc(y, X[:, j])
        null = np.array([auc(yp, X[:, j]) for yp in (rng.permutation(y) for _ in range(perms))])
        p2 = (np.sum(np.abs(null - 0.5) >= abs(obs - 0.5)) + 1) / (perms + 1)
        out[nm] = {"raw_auroc": round(float(obs), 3), "p_two_sided": round(float(p2), 3)}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", default="ad-combo-explorer/public/data/pair_evaluations.json")
    ap.add_argument("--out", default="data/robust_eval.json")
    ap.add_argument("--repeats", type=int, default=50)
    ap.add_argument("--perms", type=int, default=200)
    a = ap.parse_args()
    rng = np.random.default_rng(42)

    P = json.loads(Path(a.pairs).read_text(encoding="utf-8"))
    y = np.array([p["ground_truth"] == "Positive" for p in P], dtype=int)
    g = np.array([p["pmid"] or p["pair_id"] for p in P])
    nm = lambda p: [p["network_metrics"][k] for k in ("proximity_z_a", "proximity_z_b", "separation_sab")]  # noqa: E731
    X_kg = np.array([nm(p) for p in P], float)
    ver = []
    for p in P:
        cl = p["advocate_claims"] + p["skeptic_claims"]
        ver.append(sum(c["kg_status"] == "Supported" for c in cl) / max(1, len(cl)))
    X_fused = np.column_stack([X_kg, ver, [pos_prob(p["verdicts"]["llm_kg_verified"]) for p in P]])

    llm = np.array([pos_prob(p["verdicts"]["llm_only"]) for p in P])
    llm_pred = np.array([int(p["verdicts"]["llm_only"]["label"] == "Positive") for p in P])

    res = {
        "n": len(y), "pos": int(y.sum()), "neg": int((1 - y).sum()),
        "KG-only (z-scores)": eval_cv_arm(X_kg, y, g, a.repeats, a.perms, rng),
        "LLM-only (score)": eval_score_arm(llm, llm_pred, y, a.perms, rng),
        "LLM + KG verified (fused)": eval_cv_arm(X_fused, y, g, a.repeats, a.perms, rng),
        "raw_feature_tests": raw_feature_tests(
            np.column_stack([X_kg, ver, [pos_prob(p["verdicts"]["llm_kg_verified"]) for p in P], llm]),
            ["proximity_z_a", "proximity_z_b", "separation_sab", "verified_ratio", "judge_prob_with_kg", "llm_only_prob"],
            y, rng),
    }
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(f"n={res['n']} (pos {res['pos']}, neg {res['neg']})")
    print(f"{'arm':<28}{'AUROC':>7}{'95% CI':>16}{'MCC':>7}{'null AUROC':>12}{'p(>=)':>7}{'p(<=)':>7}")
    for k, v in res.items():
        if k == "raw_feature_tests":
            print("\nModel-free feature tests (primary signal test):")
            for fn, t in v.items():
                print(f"  {fn:<22} AUROC {t['raw_auroc']:.3f}   two-sided p = {t['p_two_sided']:.3f}")
        elif isinstance(v, dict):
            print(f"{k:<28}{v['auroc_mean']:>7}{str(v['auroc_ci95']):>16}{v['mcc_mean']:>7}"
                  f"{v['null_auroc_mean']:>12}{v['p_vs_null']:>7}{v['p_below_null']:>7}")


if __name__ == "__main__":
    main()
