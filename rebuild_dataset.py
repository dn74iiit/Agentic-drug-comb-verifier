#!/usr/bin/env python3
"""
Rebuild the labelled pair set as explicit, nested tiers (instead of one hard cut to 50 pairs).

Tiers (each is a subset of the one above):
  T0  raw           all 280 Coated-LLM rows
  T1  audit_clean   audit_status == Kept, plus one representative of each Duplicate group whose
                    pair has no Kept copy (so a pair is never silently lost)
  T2  kg_resolved   both drugs resolve to a PrimeKG DrugBank ID with the pipeline's own mapper
                    (not the audit's `mapped_in_primekg` flag)
  T3  kg_targets    both drugs additionally have >=1 drug_protein target in the PPI network,
                    i.e. network proximity/separation can actually be computed

LLM-only arms can be scored on T1 (no KG needed); KG-dependent arms on T2/T3.
Writes data/rebuilt_dataset.json and prints the funnel with class counts per tier.

Usage: python rebuild_dataset.py [--audit PATH] [--kg PATH] [--out PATH]
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

import run_pipeline as rp


def norm_pair(a: str, b: str) -> tuple[str, ...]:
    def n(s: str) -> str:
        s = re.sub(r"\([^)]*\)", " ", str(s).lower())
        return re.sub(r"[^a-z0-9]+", " ", s).strip()

    return tuple(sorted((n(a), n(b))))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audit", default="ad-combo-explorer/public/data/audit_dataset.json")
    ap.add_argument("--kg", default="data/primekg/kg.csv")
    ap.add_argument("--cache-dir", default="pipeline_cache")
    ap.add_argument("--out", default="data/rebuilt_dataset.json")
    args = ap.parse_args()

    rows = json.loads(Path(args.audit).read_text(encoding="utf-8"))
    cache = Path(args.cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    kg = rp.load_primekg_and_ddi_lookup(Path(args.kg), cache)
    d2p = kg["drug_to_proteins"]
    lcc = set(max(__import__("networkx").connected_components(kg["ppi_graph"]), key=len))

    kept_keys = {norm_pair(r["drug_a"], r["drug_b"]) for r in rows if r["audit_status"] == "Kept"}
    seen_dup: set = set()
    out = []
    for r in rows:
        key = norm_pair(r["drug_a"], r["drug_b"])
        tier = 0
        if r["audit_status"] == "Kept":
            tier = 1
        elif r["audit_status"] == "Duplicate" and key not in kept_keys and key not in seen_dup:
            seen_dup.add(key)
            tier = 1
        ida = idb = None
        if tier >= 1:
            ida, _, _ = rp.map_drug_to_primekg(r["drug_a"], kg["kg_drug_exact"], kg["kg_drug_lower"])
            idb, _, _ = rp.map_drug_to_primekg(r["drug_b"], kg["kg_drug_exact"], kg["kg_drug_lower"])
            if ida and idb:
                tier = 2
                ok = lambda d: len(set(d2p.get(d, {}).keys()) & lcc) >= 1  # noqa: E731
                if ok(ida) and ok(idb):
                    tier = 3
        out.append(
            {
                "row_id": r["row_id"],
                "drug_a": r["drug_a"],
                "drug_b": r["drug_b"],
                "label": r["original_label"],
                "pmid": r["pmid"],
                "audit_status": r["audit_status"],
                "id_a": ida,
                "id_b": idb,
                "tier": tier,
            }
        )

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"{'tier':<14}{'n':>5}{'pos':>6}{'neg':>5}{'PMIDs':>7}")
    for name, t in (("T0 raw", 0), ("T1 audit_clean", 1), ("T2 kg_resolved", 2), ("T3 kg_targets", 3)):
        sub = [o for o in out if o["tier"] >= t]
        c = Counter(o["label"] for o in sub)
        print(f"{name:<14}{len(sub):>5}{c['Positive']:>6}{c['Negative']:>5}{len({o['pmid'] for o in sub}):>7}")


if __name__ == "__main__":
    main()
