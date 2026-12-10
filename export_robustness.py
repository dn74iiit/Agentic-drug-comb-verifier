#!/usr/bin/env python3
"""Bundle tier counts, degree-balance checks, RAG human agreement, and robust_eval outputs
into ad-combo-explorer/public/data/robustness.json for the explorer's Robustness tab."""
import json
from collections import Counter
from pathlib import Path


def _load_tier_block(d: dict) -> dict:
    arms = {
        k: v
        for k, v in (d.get("arms") or d).items()
        if isinstance(v, dict) and "auroc_mean" in v
    }
    return {
        "n": int(d["n"]),
        "pos": int(d["pos"]),
        "neg": int(d["neg"]),
        "arms": arms,
        "feature_tests": d.get("raw_feature_tests", {}),
    }


def _load_optional(path_str: str) -> dict | None:
    p = Path(path_str)
    if not p.exists():
        return None
    return _load_tier_block(json.loads(p.read_text(encoding="utf-8")))


def main() -> None:
    repo_root = Path(__file__).resolve().parent
    tiers_raw = json.loads((repo_root / "data/rebuilt_dataset.json").read_text(encoding="utf-8"))
    names = {0: "Raw rows", 1: "Audit-clean", 2: "Both drugs in PrimeKG", 3: "Both drugs have targets"}
    tiers = []
    for t in range(4):
        sub = [r for r in tiers_raw if r["tier"] >= t]
        c = Counter(r["label"] for r in sub)
        tiers.append({"tier": names[t], "n": len(sub), "pos": c["Positive"], "neg": c["Negative"]})

    bm_path = repo_root / "data/benchmark_tiers.json"
    benchmark_summary = {}
    if bm_path.exists():
        bm = json.loads(bm_path.read_text(encoding="utf-8"))
        benchmark_summary = bm.get("summary", {})
        if benchmark_summary:
            tiers.append(
                {
                    "tier": "Tier 1 Lit + 9 Failed RCTs",
                    "n": int(benchmark_summary["tier_1_n"]),
                    "pos": int(benchmark_summary["tier_1_pos"]),
                    "neg": int(benchmark_summary["tier_1_neg"]),
                }
            )
            tiers.append(
                {
                    "tier": "Tier 2 Balanced (1:1)",
                    "n": int(benchmark_summary["tier_2_n"]),
                    "pos": int(benchmark_summary["tier_2_pos"]),
                    "neg": int(benchmark_summary["tier_2_neg"]),
                }
            )

    re_path = repo_root / "data/robust_eval.json"
    robust_data = json.loads(re_path.read_text(encoding="utf-8"))
    tier1_block = _load_tier_block(robust_data["tier1"])
    tier2_block = _load_tier_block(robust_data["tier2"])

    rag_val_path = repo_root / "data/pubmed_rag_validation.json"
    rag_validation = None
    if rag_val_path.exists():
        rv = json.loads(rag_val_path.read_text(encoding="utf-8"))
        rag_validation = {
            "n_overlap_unverifiable": rv.get("n_overlap_unverifiable", 0),
            "exact_3class_agreement": rv.get("exact_3class_agreement", 0.0),
            "exact_3class_matches": rv.get("exact_3class_matches", 0),
            "binary_supported_agreement": rv.get("binary_supported_agreement", 0.0),
            "binary_supported_matches": rv.get("binary_supported_matches", 0),
            "cohen_kappa_3class": rv.get("cohen_kappa_3class", 0.0),
            "confusion_matrix": rv.get("confusion_matrix", {}),
        }

    orig_block = _load_optional(str(repo_root / "analysis/robust_eval_original_verdicts.json"))
    v11_old_block = _load_optional(str(repo_root / "analysis/rerun_judge_v1.1/robust_eval.json"))

    out = {
        "generated_from": "rebuild_dataset.py, pubmed_groq_verify.py, run_pipeline.py, robust_eval.py",
        "tiers": tiers,
        "benchmark_summary": benchmark_summary,
        "rag_validation": rag_validation,
        "tier1": tier1_block,
        "tier2": tier2_block,
        "original_judge": orig_block or tier1_block,
        "judge_v1_1": tier2_block,
        "legacy_judge_v1_1_tier1": v11_old_block,
    }
    out_path = repo_root / "ad-combo-explorer/public/data/robustness.json"
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print("Exported robustness.json ->", out_path)
    print("Tiers:", len(tiers), "| Tier1 arms:", list(tier1_block["arms"]), "| Tier2 arms:", list(tier2_block["arms"]))


if __name__ == "__main__":
    main()
