#!/usr/bin/env python3
"""
Build Compact Browser Drug Index (`drug_index.json`)
====================================================

Reads `data/primekg/kg.csv`, `pipeline_cache/primekg_ddi_lookup.tsv.gz`,
and `results.json` (without modifying `results.json`) to export a compact
`drug_index.json` (< 10 MB) covering 1,500+ PrimeKG drugs with targets,
DrugBank DDI partner lists, 13 disease gene sets, and 1-hop PPI neighbors
for instant in-browser combination analysis across 1,124,250+ pairs.
"""

from __future__ import annotations

import gzip
import json
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import pandas as pd

KG_PATH = Path("data/primekg/kg.csv")
DDI_TSV_PATH = Path("pipeline_cache/primekg_ddi_lookup.tsv.gz")
RESULTS_PATH = Path("results.json")
OUT_PATH = Path("drug_index.json")

TARGET_DRUG_COUNT = 1520  # 1,520 * 1,519 / 2 = 1,154,440 combinations (> 1,124,250)
MAX_BYTES = 10 * 1024 * 1024  # Strictly under 10 MB


def main() -> None:
    t0 = time.time()
    if not RESULTS_PATH.exists():
        raise FileNotFoundError("results.json not found.")
    if not DDI_TSV_PATH.exists():
        raise FileNotFoundError(f"{DDI_TSV_PATH} not found.")

    results = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    kg_idx = results.get("kg_index", {})
    name_lookup: dict[str, list[str]] = kg_idx.get("drug_names", {})

    # Ensure every drug appearing in our 13 disease cohorts (that has drug_protein edges) is included
    cohort_drug_names: set[str] = set()
    for d_info in results.get("diseases", {}).values():
        for p in d_info.get("pairs", []):
            cohort_drug_names.add(str(p["drug_a"]).strip().lower())
            cohort_drug_names.add(str(p["drug_b"]).strip().lower())

    print(f"Streaming {KG_PATH} for drug_protein and protein_protein edges...")
    d2p: dict[str, set[str]] = defaultdict(set)
    id_to_name: dict[str, str] = {}
    ppi_neighbors: dict[str, set[str]] = defaultdict(set)

    usecols = ["relation", "x_id", "x_type", "x_name", "y_id", "y_type", "y_name"]
    for chunk in pd.read_csv(KG_PATH, usecols=usecols, chunksize=500_000, low_memory=False):
        dp = chunk[chunk["relation"] == "drug_protein"]
        if len(dp) > 0:
            for xt, xid, xname, yt, yid, yname in zip(
                dp["x_type"].astype(str),
                dp["x_id"].astype(str),
                dp["x_name"].astype(str),
                dp["y_type"].astype(str),
                dp["y_id"].astype(str),
                dp["y_name"].astype(str),
            ):
                if xt == "drug" and yt == "gene/protein":
                    d2p[xid].add(yname.strip())
                    id_to_name[xid] = xname.strip()
                elif yt == "drug" and xt == "gene/protein":
                    d2p[yid].add(xname.strip())
                    id_to_name[yid] = yname.strip()

        pp = chunk[chunk["relation"] == "protein_protein"]
        if len(pp) > 0:
            for xn, yn in zip(pp["x_name"].astype(str), pp["y_name"].astype(str)):
                u, v = xn.strip(), yn.strip()
                ppi_neighbors[u].add(v)
                ppi_neighbors[v].add(u)

    # Select cohort drugs with targets first, then top PrimeKG drugs by target richness
    name_lower_to_id = {nm.lower(): did for did, nm in id_to_name.items()}
    must_ids: set[str] = set()
    for nm in cohort_drug_names:
        if nm in name_lookup and name_lookup[nm][0] in d2p:
            must_ids.add(name_lookup[nm][0])
        elif nm in name_lower_to_id and name_lower_to_id[nm] in d2p:
            must_ids.add(name_lower_to_id[nm])

    ranked_ids = sorted(d2p.keys(), key=lambda d: (-len(d2p[d]), id_to_name.get(d, d)))
    selected_ids: list[str] = sorted(must_ids, key=lambda d: id_to_name.get(d, d))
    for did in ranked_ids:
        if len(selected_ids) >= TARGET_DRUG_COUNT:
            break
        if did not in must_ids:
            selected_ids.append(did)

    sel_set = set(selected_ids)
    print(f"Selected {len(selected_ids)} drugs ({len(must_ids)} cohort drugs + {len(selected_ids) - len(must_ids)} top FDA/PrimeKG drugs)")

    # Load stripped DrugBank DDI pairs from pipeline_cache/primekg_ddi_lookup.tsv.gz
    ddi_partners: dict[str, list[str]] = defaultdict(list)
    ddi_pair_count = 0
    with gzip.open(DDI_TSV_PATH, "rt", encoding="utf-8") as gz:
        next(gz, None)  # skip header
        for line in gz:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 2:
                continue
            a, b = parts[0], parts[1]
            if a in sel_set and b in sel_set:
                ddi_pair_count += 1
                ddi_partners[a].append(b)
                ddi_partners[b].append(a)

    for did in selected_ids:
        ddi_partners[did].sort()

    # Disease gene sets for all 13 diseases
    disease_genes: dict[str, list[str]] = {
        dk: sorted({str(g).strip().upper() for g in g_list})
        for dk, g_list in kg_idx.get("disease_genes", {}).items()
    }

    # Collect 1-hop PPI neighbors for all targets of the selected 1,520 drugs
    all_targets = sorted({prot for did in selected_ids for prot in d2p[did]})
    target_ppi_neighbors: dict[str, list[str]] = {}
    for t in all_targets:
        nbrs = sorted(ppi_neighbors.get(t, set()))
        if nbrs:
            target_ppi_neighbors[t] = nbrs

    drugs_payload: dict[str, dict[str, Any]] = {}
    for did in sorted(selected_ids, key=lambda d: id_to_name[d].lower()):
        drugs_payload[did] = {
            "name": id_to_name[did],
            "targets": sorted(d2p[did]),
            "ddi_partners": ddi_partners.get(did, []),
        }

    combo_count = len(selected_ids) * (len(selected_ids) - 1) // 2
    payload = {
        "meta": {
            "drug_count": len(selected_ids),
            "combination_count": combo_count,
            "disease_count": len(disease_genes),
            "ddi_pairs_indexed": ddi_pair_count,
            "target_count": len(all_targets),
        },
        "disease_genes": disease_genes,
        "target_ppi_neighbors": target_ppi_neighbors,
        "drugs": drugs_payload,
    }

    text = json.dumps(payload, separators=(",", ":"))
    # If symmetric ddi_partners ever pushes JSON near 10 MB, deduplicate canonical (b > a)
    if len(text.encode("utf-8")) >= MAX_BYTES:
        print(f"Symmetric payload ({len(text.encode('utf-8')) / 1024 / 1024:.2f} MB) >= 10 MB; switching to canonical (id_b > id_a) DDI partner lists...")
        for did in selected_ids:
            drugs_payload[did]["ddi_partners"] = [p for p in drugs_payload[did]["ddi_partners"] if p > did]
        payload["meta"]["ddi_storage"] = "canonical_upper"
        text = json.dumps(payload, separators=(",", ":"))
    else:
        payload["meta"]["ddi_storage"] = "symmetric"
        text = json.dumps(payload, separators=(",", ":"))

    OUT_PATH.write_text(text, encoding="utf-8")
    size_mb = OUT_PATH.stat().st_size / (1024 * 1024)
    assert size_mb < 10.0, f"drug_index.json exceeded 10 MB: {size_mb:.2f} MB"
    print(
        f"Exported {OUT_PATH} in {time.time() - t0:.1f}s | "
        f"size={size_mb:.2f} MB (< 10 MB) | drugs={len(selected_ids):,} | "
        f"combinations={combo_count:,} | DDI storage={payload['meta']['ddi_storage']}"
    )


if __name__ == "__main__":
    main()
