#!/usr/bin/env python3
"""Bundle tier counts + robust_eval outputs into ad-combo-explorer/public/data/robustness.json
for the explorer's Robustness tab. Inputs are produced by rebuild_dataset.py and robust_eval.py."""
import json
from collections import Counter
from pathlib import Path

tiers_raw = json.loads(Path("data/rebuilt_dataset.json").read_text())
names = {0: "Raw rows", 1: "Audit-clean", 2: "Both drugs in PrimeKG", 3: "Both drugs have targets"}
tiers = []
for t in range(4):
    sub = [r for r in tiers_raw if r["tier"] >= t]
    c = Counter(r["label"] for r in sub)
    tiers.append({"tier": names[t], "n": len(sub), "pos": c["Positive"], "neg": c["Negative"]})

def load(p):
    d = json.loads(Path(p).read_text())
    arms = {k: v for k, v in d.items() if isinstance(v, dict) and "auroc_mean" in v}
    return {"n": d["n"], "pos": d["pos"], "neg": d["neg"], "arms": arms, "feature_tests": d.get("raw_feature_tests", {})}

out = {
    "generated_from": "rebuild_dataset.py, robust_eval.py",
    "tiers": tiers,
    "original_judge": load("analysis/robust_eval_original_verdicts.json"),
    "judge_v1_1": load("analysis/rerun_judge_v1.1/robust_eval.json"),
}
Path("ad-combo-explorer/public/data/robustness.json").write_text(json.dumps(out, indent=1))
print(json.dumps(out["tiers"]), list(out["judge_v1_1"]["arms"]))
