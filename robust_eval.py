#!/usr/bin/env python3
"""
Robust Statistical Evaluation Across Tier 1 (n=50) & Tier 2 (n=86) (Goal 4)
==========================================================================
Computes for BOTH cohorts (`Tier 1: 43 Pos, 7 Lit Neg` and `Tier 2: 43 Pos, 43 Balanced Neg`):
  - All 4 arms: Naive Overlap, KG-Only, LLM-Only (Judge v1.1 3-pass), LLM + KG + PubMed RAG
  - 50-repeat PMID/pair-grouped 5-fold CV (StratifiedGroupKFold)
  - Balanced Accuracy, MCC, AUROC, AUPRC
  - Bootstrap 95% CIs (1,000 resamples)
  - 1,000-permutation null p-values (`p_vs_null`, `p_below_null`)
  - Model-free single-feature two-sided permutation tests (5,000 permutations)
"""
from __future__ import annotations

import argparse
import json
import os
import warnings
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    balanced_accuracy_score,
    matthews_corrcoef,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.preprocessing import StandardScaler

warnings.filterwarnings("ignore")


def pos_prob(v: dict[str, Any]) -> float:
    if v is None:
        return 0.5
    if "p_positive" in v and v["p_positive"] is not None:
        return float(v["p_positive"])
    conf = float(v["confidence"])
    return conf if v["label"] == "Positive" else 1.0 - conf


def cv_oof(X: np.ndarray, y: np.ndarray, g: np.ndarray, seed: int, k: int = 5) -> tuple[np.ndarray, np.ndarray]:
    neg_g = len(set(g[y == 0]))
    pos_g = len(set(g[y == 1]))
    k_eff = min(k, max(2, min(neg_g, pos_g)))
    oof = np.zeros(len(y), dtype=float)
    pred = np.zeros(len(y), dtype=int)

    for tr, te in StratifiedGroupKFold(k_eff, shuffle=True, random_state=seed).split(X, y, g):
        if len(set(y[tr])) < 2:
            maj = int(round(y[tr].mean()))
            pred[te] = maj
            oof[te] = float(maj)
            continue
        sc = StandardScaler().fit(X[tr])
        clf = LogisticRegression(C=0.5, class_weight="balanced", max_iter=1000, random_state=42)
        clf.fit(sc.transform(X[tr]), y[tr])
        oof[te] = clf.predict_proba(sc.transform(X[te]))[:, 1]
        pred[te] = clf.predict(sc.transform(X[te]))
    return oof, pred


def safe_auc(y: np.ndarray, s: np.ndarray) -> float:
    return float(roc_auc_score(y, s)) if len(set(y)) == 2 else 0.5


def safe_ap(y: np.ndarray, s: np.ndarray) -> float:
    return float(average_precision_score(y, s)) if len(set(y)) == 2 else float(np.mean(y))


def _perm_worker(task: tuple[np.ndarray, np.ndarray, np.ndarray, int]) -> float:
    X, yp, g, seed = task
    o, _ = cv_oof(X, yp, g, seed)
    return safe_auc(yp, o)


def eval_cv_arm(
    X: np.ndarray, y: np.ndarray, g: np.ndarray, repeats: int, perms: int, rng: np.random.Generator
) -> dict[str, Any]:
    aucs, aps, mccs, bals, oofs = [], [], [], [], []
    for r in range(repeats):
        o, p = cv_oof(X, y, g, r)
        aucs.append(safe_auc(y, o))
        aps.append(safe_ap(y, o))
        mccs.append(float(matthews_corrcoef(y, p)))
        bals.append(float(balanced_accuracy_score(y, p)))
        oofs.append(o)

    mean_oof = np.mean(oofs, axis=0)
    tasks = [
        (X, rng.permutation(y), g, int(rng.integers(1_000_000)))
        for _ in range(perms)
    ]
    n_workers = min(max(1, (os.cpu_count() or 4) - 1), 8)
    if n_workers > 1 and perms >= 100:
        with ProcessPoolExecutor(max_workers=n_workers) as pool:
            null = list(pool.map(_perm_worker, tasks, chunksize=max(1, perms // (n_workers * 4))))
    else:
        null = [_perm_worker(t) for t in tasks]

    boots = []
    for _ in range(1000):
        idx = rng.integers(0, len(y), len(y))
        if len(set(y[idx])) == 2:
            boots.append(safe_auc(y[idx], mean_oof[idx]))

    obs = float(np.mean(aucs))
    return {
        "auroc_mean": round(obs, 4),
        "auroc_ci95": [round(float(v), 4) for v in np.percentile(boots, [2.5, 97.5])],
        "auprc_mean": round(float(np.mean(aps)), 4),
        "balanced_acc_mean": round(float(np.mean(bals)), 4),
        "mcc_mean": round(float(np.mean(mccs)), 4),
        "null_auroc_mean": round(float(np.mean(null)), 4),
        "p_vs_null": round(float((np.sum(np.array(null) >= obs) + 1) / (len(null) + 1)), 4),
        "p_below_null": round(float((np.sum(np.array(null) <= obs) + 1) / (len(null) + 1)), 4),
    }


def eval_score_arm(
    s: np.ndarray, pred: np.ndarray, y: np.ndarray, perms: int, rng: np.random.Generator
) -> dict[str, Any]:
    obs = safe_auc(y, s)
    null = np.array([safe_auc(rng.permutation(y), s) for _ in range(perms)])
    boots = []
    for _ in range(1000):
        idx = rng.integers(0, len(y), len(y))
        if len(set(y[idx])) == 2:
            boots.append(safe_auc(y[idx], s[idx]))

    return {
        "auroc_mean": round(obs, 4),
        "auroc_ci95": [round(float(v), 4) for v in np.percentile(boots, [2.5, 97.5])],
        "auprc_mean": round(safe_ap(y, s), 4),
        "balanced_acc_mean": round(float(balanced_accuracy_score(y, pred)), 4),
        "mcc_mean": round(float(matthews_corrcoef(y, pred)), 4),
        "null_auroc_mean": round(float(np.mean(null)), 4),
        "p_vs_null": round(float((np.sum(null >= obs) + 1) / (len(null) + 1)), 4),
        "p_below_null": round(float((np.sum(null <= obs) + 1) / (len(null) + 1)), 4),
    }


def raw_feature_tests(
    X: np.ndarray, names: list[str], y: np.ndarray, rng: np.random.Generator, perms: int = 5000
) -> dict[str, Any]:
    out = {}
    for j, nm in enumerate(names):
        obs = safe_auc(y, X[:, j])
        null = np.array([safe_auc(rng.permutation(y), X[:, j]) for _ in range(perms)])
        p2 = (np.sum(np.abs(null - 0.5) >= abs(obs - 0.5)) + 1) / (perms + 1)
        out[nm] = {"raw_auroc": round(obs, 4), "p_two_sided": round(float(p2), 4)}
    return out


def compute_naive_overlap_fallback(p: dict[str, Any]) -> int:
    """Fallback Naive Overlap calculation if `naive_overlap_pred` is omitted."""
    if "naive_overlap_pred" in p:
        return int(p["naive_overlap_pred"])
    sg = p.get("subgraph", {})
    ad_genes = {n["id"] for n in sg.get("nodes", []) if n.get("type") == "ad_gene"}
    da = p["drug_a"]
    db = p["drug_b"]
    ta = {e["target"] for e in sg.get("edges", []) if e.get("relation") == "drug_protein" and e.get("source") == da}
    tb = {e["target"] for e in sg.get("edges", []) if e.get("relation") == "drug_protein" and e.get("source") == db}
    ov_a = ta & ad_genes
    ov_b = tb & ad_genes
    return 1 if (ov_a and ov_b and ov_a.isdisjoint(ov_b)) else 0


def evaluate_cohort(
    pairs: list[dict[str, Any]],
    repeats: int,
    perms: int,
    seed: int = 42,
) -> dict[str, Any]:
    rng = np.random.default_rng(seed)
    y = np.array([1 if p["ground_truth"] == "Positive" else 0 for p in pairs], dtype=int)
    g = np.array([p["pmid"] if p.get("pmid") else f"no_pmid_{p['pair_id']}" for p in pairs])

    naive_pred = np.array([compute_naive_overlap_fallback(p) for p in pairs], dtype=int)
    X_kg = np.array(
        [
            [
                p["network_metrics"]["proximity_z_a"],
                p["network_metrics"]["proximity_z_b"],
                p["network_metrics"]["separation_sab"],
            ]
            for p in pairs
        ],
        dtype=float,
    )

    sup_ratios, ref_ratios, llm_p, judge_rag_p = [], [], [], []
    llm_pred = []
    for p in pairs:
        claims = p["advocate_claims"] + p["skeptic_claims"]
        n_sup = sum(1 for c in claims if (c.get("rag_status") or c.get("kg_status")) == "Supported")
        n_ref = sum(1 for c in claims if (c.get("rag_status") or c.get("kg_status")) in {"Refuted", "Contradicted"})
        sup_ratios.append(n_sup / max(1, len(claims)))
        ref_ratios.append(n_ref / max(1, len(claims)))

        vo = p["verdicts"]["llm_only"]
        vr = p["verdicts"]["llm_kg_verified"]
        po = pos_prob(vo)
        pr = pos_prob(vr)
        llm_p.append(po)
        llm_pred.append(1 if po >= 0.5 else 0)
        judge_rag_p.append(pr)

    llm_p_arr = np.array(llm_p, dtype=float)
    llm_pred_arr = np.array(llm_pred, dtype=int)
    sup_arr = np.array(sup_ratios, dtype=float)
    ref_arr = np.array(ref_ratios, dtype=float)
    jrag_arr = np.array(judge_rag_p, dtype=float)

    X_fused = np.column_stack([X_kg, sup_arr, ref_arr, jrag_arr])

    arms = {
        "Coated-LLM Naive Overlap": eval_score_arm(naive_pred.astype(float), naive_pred, y, perms, rng),
        "KG-Only (z-scores)": eval_cv_arm(X_kg, y, g, repeats, perms, rng),
        "LLM-Only (Judge v1.1, 3-pass)": eval_score_arm(llm_p_arr, llm_pred_arr, y, perms, rng),
        "LLM + KG + PubMed RAG": eval_cv_arm(X_fused, y, g, repeats, perms, rng),
    }

    feat_tests = raw_feature_tests(
        np.column_stack([X_kg, sup_arr, ref_arr, jrag_arr, llm_p_arr]),
        [
            "proximity_z_a",
            "proximity_z_b",
            "separation_sab",
            "rag_supported_ratio",
            "rag_refuted_ratio",
            "judge_prob_kg_rag",
            "llm_only_prob",
        ],
        y,
        rng,
        perms=max(perms, 2000),
    )

    return {
        "n": int(len(y)),
        "pos": int(y.sum()),
        "neg": int((1 - y).sum()),
        "arms": arms,
        "raw_feature_tests": feat_tests,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", default="ad-combo-explorer/public/data/pair_evaluations.json")
    ap.add_argument("--out", default="data/robust_eval.json")
    ap.add_argument("--repeats", type=int, default=50)
    ap.add_argument("--perms", type=int, default=1000)
    args = ap.parse_args()

    all_pairs = json.loads(Path(args.pairs).read_text(encoding="utf-8"))
    tier1_pairs = [p for p in all_pairs if p.get("benchmark_tier", "Tier 1") == "Tier 1"]
    if not tier1_pairs:
        tier1_pairs = all_pairs[:50]

    res_t1 = evaluate_cohort(tier1_pairs, args.repeats, args.perms, seed=42)
    res_t2 = evaluate_cohort(all_pairs, args.repeats, args.perms, seed=43)

    payload = {
        "tier1": res_t1,
        "tier2": res_t2,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(payload, indent=2), encoding="utf-8")

    for name, block in (("TIER 1 (Lit Only)", res_t1), ("TIER 2 (Powered Balanced 1:1)", res_t2)):
        print(f"\n=== {name}: n={block['n']} (Pos={block['pos']}, Neg={block['neg']}) ===")
        print(f"{'Arm':<31} {'AUROC':>7} {'95% CI':>16} {'BalAcc':>7} {'MCC':>7} {'NullAUC':>8} {'p_null':>7}")
        for aname, av in block["arms"].items():
            ci_str = f"[{av['auroc_ci95'][0]:.2f}, {av['auroc_ci95'][1]:.2f}]"
            print(
                f"{aname:<31} {av['auroc_mean']:>7.3f} {ci_str:>16} "
                f"{av['balanced_acc_mean']:>7.3f} {av['mcc_mean']:>7.3f} "
                f"{av['null_auroc_mean']:>8.3f} {av['p_vs_null']:>7.4f}"
            )
        print("  Single-Feature Permutation Tests:")
        for fn, ft in block["raw_feature_tests"].items():
            print(f"    {fn:<22} AUROC={ft['raw_auroc']:.3f}  p={ft['p_two_sided']:.4f}")


if __name__ == "__main__":
    main()
