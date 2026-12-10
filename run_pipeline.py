#!/usr/bin/env python3
"""
Disease-Agnostic 4-Agent Drug-Combination Ranker with PrimeKG Verification (Groq API)
====================================================================================

Single-file Google Colab / local Python pipeline that evaluates clean,
PrimeKG-mapped drug combinations across Alzheimer's disease, Parkinson's
disease, and Type 2 Diabetes using:
  - PrimeKG (`drug_protein` + `protein_protein` ONLY; `drug_drug` isolated
    separately as a DrugBank DDI safety-warning lookup)
  - Network-medicine graph math (`networkx` + `scipy` shortest paths, Cheng
    et al. 2019 / Guney et al. 2016 degree-matched null z-scores and s_AB)
  - Free Groq API (`https://api.groq.com/openai/v1/chat/completions`):
      * `openai/gpt-oss-20b` for Agent 1 (Advocate), Agent 2 (Skeptic), & Probe
      * `openai/gpt-oss-120b` for Agent 4 (Judge: LLM-Only & LLM + KG Verified)
    with concise prompts (<350 tokens), atomic `groq_cache.json` persistence,
    4-second rate-limit spacing, and HTTP 429 `retry-after` auto-retry.
  - 5-fold paper/pair-grouped cross-validation across 4 arms and exports:
      * 4 React app JSON files in `public/data/` (Alzheimer's, `is_mock: false`)
      * Multi-disease `./results.json` (AD, Parkinson's, T2D + compact `kg_index`)
        for standalone GitHub Pages `index.html`.

Colab / Local Quickstart:
  !pip install -q networkx pandas numpy scikit-learn scipy
  export GROQ_API_KEY="gsk_..."
  python run_pipeline.py
"""

from __future__ import annotations

import argparse
import gc
import gzip
import hashlib
import json
import os
import random
import re
import ssl
import threading
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict, deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import networkx as nx
import numpy as np
import pandas as pd
from scipy.sparse.csgraph import shortest_path
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    balanced_accuracy_score,
    matthews_corrcoef,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.preprocessing import StandardScaler

# =============================================================================
# PARAMETERIZED CONFIGURATION
# =============================================================================
DISEASE_NAME = "Alzheimer's disease"
DISEASE_GENES_PATH = "Agora-gene-list.csv"
AUDIT_DATASET_PATH = "audit_dataset.json"
PRIMEKG_PATH = "kg.csv"
OUTPUT_DIR = "public/data"
RESULTS_JSON_PATH = "results.json"
CACHE_DIR = "pipeline_cache"

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
ADVOCATE_SKEPTIC_MODEL = "openai/gpt-oss-20b"
JUDGE_MODEL = "openai/gpt-oss-120b"
PROMPT_VERSION = "groq-v1.2-rag"  # v1.2: merges PrimeKG + Blind PubMed RAG statuses and 3-pass temp=0.3 Judge v1.1
JUDGE_PASSES = 3
JUDGE_TEMPERATURE = 0.3

# Shared judge instructions. Judge v1.1 adds an explicit positive outcome definition and qualitative
# prior; v1.2 merges PubMed RAG evidence and keeps Unsupported strictly neutral.
JUDGE_RULES = (
    "Agent 4 (Judge) for {disease}. Estimate p_positive = probability that this drug combination "
    "provides a real therapeutic benefit in {disease}. Treat the debate fairly: the Skeptic is "
    "instructed to attack every pair, so critique alone is NOT proof of failure; weigh actual "
    "antagonism, redundancy, or absent efficacy against plausible complementary synergy. "
    "Use the full 0.01-0.99 range. JSON only."
)
MIN_CALL_INTERVAL_SEC = 4.0
MAX_RETRIES_429 = 8

N_NULL_SAMPLES = 500          # Degree-matched random samples (200 - 1,000)
SIGNIFICANCE_THRESHOLD_Z = -1.65
SEED = 42
HUMAN_AUDIT_SAMPLE_SIZE = 50
PRIMEKG_COHORT_POS = 10
PRIMEKG_COHORT_NEG = 5

DDI_WARNING_TEMPLATE = (
    "PrimeKG labels this DrugBank DDI as '{disp}'; excluded from verifier "
    "and flagged for safety review (all 2.67M DrugBank drug_drug edges are "
    "hardcoded as 'synergistic interaction' in PrimeKG build_graph.ipynb:L832)."
)

# Deterministic synonym table mapping Coated-LLM drug strings -> PrimeKG lowercase names
SYNONYM_MAP: dict[str, str] = {
    "aspirin": "acetylsalicylic acid",
    "aricept": "donepezil",
    "rapamycin": "sirolimus",
    "egcg": "epigallocatechin gallate",
    "(-)-epigallocatechin-3-gallate": "epigallocatechin gallate",
    "epigallocatechin gallate": "epigallocatechin gallate",
    "alpha-tocopherol": "vitamin e",
    "α-tocopherol": "vitamin e",
    "alpha tocopherol": "vitamin e",
    "estrogens": "estradiol",
    "17beta-estradiol": "estradiol",
    "17β-estradiol": "estradiol",
    "17beta estradiol": "estradiol",
    "zinc": "zinc",
    "zinc sulphate": "zinc sulfate, unspecified form",
    "zinc sulfate": "zinc sulfate, unspecified form",
    "znso4": "zinc sulfate, unspecified form",
    "selenium": "selenium",
    "lithium": "lithium cation",
    "lithium chloride": "lithium cation",
    "licl": "lithium cation",
    "n-acetylcysteine": "acetylcysteine",
    "n acetylcysteine": "acetylcysteine",
    "sildenafil citrate": "sildenafil",
    "donepezil hcl": "donepezil",
    "huperzine a": "huperzine a",
    "vitamin c": "ascorbic acid",
    "docosahexaenoic acid": "doconexent",
    "docosahexanoic acid": "doconexent",
    "dha": "doconexent",
    "methylene blue": "methylthioninium",
    "leuco-methylthioninium bis": "methylthioninium",
    "leuco methylthioninium bis": "methylthioninium",
    "lmtm/trx0237": "methylthioninium",
    "lmtm": "methylthioninium",
    "glatiramer acetate": "glatiramer",
    "insulin": "insulin human",
    "retinoic acid": "tretinoin",
    "testosterone propionate": "testosterone",
    "l-serine": "serine",
    "l serine": "serine",
    "s-adenosyl methionine": "ademetionine",
    "r-flurbiprofen": "tarenflurbil",
    "r flurbiprofen": "tarenflurbil",
    "h89": "h-89",
    "feso4": "ferrous sulfate anhydrous",
    "continuous progesterone": "progesterone",
    "cyclic progesterone": "progesterone",
    "cannabidiol": "cannabidiol",
    "cbd": "cannabidiol",
    "chlorquine": "chloroquine",
    "chloroquine": "chloroquine",
    "infliximab": "infliximab",
    "sitagliptin": "sitagliptin",
    "erythropoietin": "erythropoietin",
    "rotenone": "rotenone",
    "cilostazol": "cilostazol",
    "pioglitazone": "pioglitazone",
    "bexarotene": "bexarotene",
    "clioquinol": "clioquinol",
    "diclofenac": "diclofenac",
    "trehalose": "trehalose",
}

NEGATION_PREFIXES = (
    "does_not_",
    "not_",
    "no_",
    "lacks_",
    "never_",
    "fails_to_",
    "unrelated_to",
)

PRIMEKG_EXTRA_DISEASES = {
    "parkinsons": {
        "display_name": "Parkinson's disease",
        "primekg_disease_name": "Parkinson disease",
    },
    "type2_diabetes": {
        "display_name": "Type 2 Diabetes",
        "primekg_disease_name": "type 2 diabetes mellitus",
    },
}


# =============================================================================
# PATH RESOLUTION & REPRODUCIBILITY HELPERS
# =============================================================================
def set_global_seed(seed: int = SEED) -> None:
    """Fix Python and NumPy random seeds."""
    random.seed(seed)
    np.random.seed(seed)


def resolve_input_path(explicit: str, candidates: list[str], label: str) -> Path:
    """Resolve an input file across Colab `/content/` and local repo layouts."""
    if explicit and Path(explicit).exists():
        return Path(explicit).resolve()
    for cand in candidates:
        p = Path(cand)
        if p.exists():
            return p.resolve()
    raise FileNotFoundError(
        f"Could not locate {label}. Checked '{explicit}' and {candidates}."
    )


def resolve_output_dir(explicit: str) -> Path:
    """Resolve output directory, preferring existing React `public/data` when found."""
    p = Path(explicit)
    if explicit != OUTPUT_DIR:
        p.mkdir(parents=True, exist_ok=True)
        return p.resolve()
    for cand in [
        "ad-combo-explorer/public/data",
        "public/data",
        "/content/public/data",
    ]:
        cp = Path(cand)
        if cp.exists():
            return cp.resolve()
    p.mkdir(parents=True, exist_ok=True)
    return p.resolve()


# =============================================================================
# STEP 1: INPUT LOADERS, PRIMEKG STREAMING & ENTITY MAPPING
# =============================================================================
def load_audit_pairs(audit_path: Path) -> tuple[list[dict[str, Any]], int, int]:
    """Load audit_dataset.json and filter strictly to Kept + mapped_in_primekg."""
    raw_rows = json.loads(audit_path.read_text(encoding="utf-8"))
    total_raw = len(raw_rows)
    corrupted_removed = sum(1 for r in raw_rows if r.get("audit_status") != "Kept")
    clean_mapped = [
        r
        for r in raw_rows
        if r.get("audit_status") == "Kept" and r.get("mapped_in_primekg") is True
    ]
    return clean_mapped, total_raw, corrupted_removed


def load_disease_genes(disease_genes_path: Path) -> set[str]:
    """Load disease gene symbols cleanly from Agora CSV or any swapped gene CSV."""
    sep = "\t" if disease_genes_path.suffix.lower() in {".tsv", ".txt"} else ","
    df = pd.read_csv(disease_genes_path, sep=sep)
    col_map = {c.strip().lower(): c for c in df.columns}
    target_col = None
    for cand in ("hgnc_symbol", "gene_symbol", "symbol", "gene", "gene_name", "target"):
        if cand in col_map:
            target_col = col_map[cand]
            break
    if target_col is None:
        target_col = df.columns[0]
    return {
        str(val).strip().upper()
        for val in df[target_col].dropna()
        if str(val).strip()
    }


def map_drug_to_primekg(
    raw_name: str,
    kg_exact: dict[str, tuple[str, str]],
    kg_lower: dict[str, tuple[str, str]],
) -> tuple[str | None, str | None, str]:
    """Map a drug string to PrimeKG (DrugBank_ID, canonical_name, method)."""
    s = str(raw_name).strip()
    if not s:
        return None, None, "unmatched"
    if s in kg_exact:
        did, kname = kg_exact[s]
        return did, kname, "exact"
    sl = s.lower()
    if sl in kg_lower:
        did, kname = kg_lower[sl]
        return did, kname, "lower"

    no_par = re.sub(r"\([^)]*\)", " ", sl)
    no_par = re.sub(r"\s+", " ", no_par).strip()
    if no_par in kg_lower:
        did, kname = kg_lower[no_par]
        return did, kname, "strip_paren"

    for p in re.findall(r"\(([^)]+)\)", sl):
        p_clean = p.strip()
        if p_clean in kg_lower:
            did, kname = kg_lower[p_clean]
            return did, kname, "in_paren"
        if p_clean in SYNONYM_MAP and SYNONYM_MAP[p_clean] in kg_lower:
            did, kname = kg_lower[SYNONYM_MAP[p_clean]]
            return did, kname, "synonym"

    candidates = [
        sl,
        no_par,
        no_par.replace("β", "beta").replace("α", "alpha").replace("-", " ").strip(),
        re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", no_par)).strip(),
    ]
    for cand in candidates:
        if cand in SYNONYM_MAP and SYNONYM_MAP[cand] in kg_lower:
            did, kname = kg_lower[SYNONYM_MAP[cand]]
            return did, kname, "synonym"

    # Salt/ester stripping fallback (e.g. hydrochloride, mesylate, fumarate, succinate)
    cur = no_par
    for _ in range(3):
        stripped = False
        for suf in (
            "dihydrochloride", "hydrochloride", "hcl", "mesylate", "methanesulfonate",
            "fumarate", "maleate", "tartrate", "bitartrate", "citrate", "succinate",
            "hemisuccinate", "sulfate", "sulphate", "phosphate", "besylate", "tosylate",
            "bromide", "hydrobromide", "chloride", "sodium", "disodium", "potassium",
            "calcium", "acetate", "propionate", "monohydrate", "dihydrate", "hydrate",
        ):
            for sep in (" ", "-", ", "):
                if cur.endswith(sep + suf):
                    cur = cur[: -len(sep + suf)].strip(" ,-")
                    stripped = True
                    break
            if stripped:
                break
        if not stripped or not cur:
            break
        if cur in kg_lower:
            did, kname = kg_lower[cur]
            return did, kname, "salt_stripped"
        if cur in SYNONYM_MAP and SYNONYM_MAP[cur] in kg_lower:
            did, kname = kg_lower[SYNONYM_MAP[cur]]
            return did, kname, "salt_synonym"

    return None, None, "unmatched"


def load_primekg_and_ddi_lookup(
    kg_path: Path, cache_dir: Path
) -> dict[str, Any]:
    """
    Stream PrimeKG `kg.csv` with bounded RAM:
      - Keep `drug_protein` and `protein_protein` edges ONLY for verification & graph math.
      - Collect `disease_protein`, `indication`, and `contraindication` for multi-disease
        Parkinson's & Type 2 Diabetes extraction.
      - Strip ALL `drug_drug` edges from verification and save separately to
        `primekg_ddi_lookup.tsv.gz`.
    """
    t0 = time.time()
    print(f"Streaming PrimeKG from: {kg_path}")

    kg_drug_exact: dict[str, tuple[str, str]] = {}
    kg_drug_lower: dict[str, tuple[str, str]] = {}
    id_to_drug_name: dict[str, str] = {}

    drug_to_proteins: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    protein_upper_map: dict[str, str] = {}
    ppi_graph = nx.Graph()

    extra_target_names = {
        cfg["primekg_disease_name"] for cfg in PRIMEKG_EXTRA_DISEASES.values()
    }
    disease_genes_by_name: dict[str, set[str]] = defaultdict(set)
    indications_by_name: dict[str, set[tuple[str, str]]] = defaultdict(set)
    contraindications_by_name: dict[str, set[tuple[str, str]]] = defaultdict(set)

    ddi_lookup: dict[tuple[str, str], str] = {}
    total_ddi_rows = 0

    usecols = [
        "relation",
        "display_relation",
        "x_id",
        "x_type",
        "x_name",
        "y_id",
        "y_type",
        "y_name",
    ]
    for chunk in pd.read_csv(
        kg_path, usecols=usecols, chunksize=500_000, low_memory=False
    ):
        for side in ("x", "y"):
            d_sub = chunk[chunk[f"{side}_type"] == "drug"][
                [f"{side}_id", f"{side}_name"]
            ].drop_duplicates()
            for did, dname in zip(
                d_sub[f"{side}_id"].astype(str), d_sub[f"{side}_name"].astype(str)
            ):
                kg_drug_exact[dname] = (did, dname)
                kg_drug_lower[dname.lower()] = (did, dname)
                id_to_drug_name[did] = dname

        dp = chunk[chunk["relation"] == "drug_protein"]
        if len(dp) > 0:
            for rel_disp, xt, xid, xname, yt, yid, yname in zip(
                dp["display_relation"].astype(str),
                dp["x_type"].astype(str),
                dp["x_id"].astype(str),
                dp["x_name"].astype(str),
                dp["y_type"].astype(str),
                dp["y_id"].astype(str),
                dp["y_name"].astype(str),
            ):
                if xt == "drug" and yt == "gene/protein":
                    did, prot = xid, yname.strip()
                elif yt == "drug" and xt == "gene/protein":
                    did, prot = yid, xname.strip()
                else:
                    continue
                drug_to_proteins[did][prot].add(rel_disp.strip())
                protein_upper_map[prot.upper()] = prot

        pp = chunk[chunk["relation"] == "protein_protein"]
        if len(pp) > 0:
            xs = pp["x_name"].astype(str).str.strip().tolist()
            ys = pp["y_name"].astype(str).str.strip().tolist()
            for u, v in zip(xs, ys):
                protein_upper_map[u.upper()] = u
                protein_upper_map[v.upper()] = v
            ppi_graph.add_edges_from(zip(xs, ys))

        dg = chunk[chunk["relation"] == "disease_protein"]
        if len(dg) > 0:
            for xt, xname, yt, yname in zip(
                dg["x_type"].astype(str),
                dg["x_name"].astype(str),
                dg["y_type"].astype(str),
                dg["y_name"].astype(str),
            ):
                dname = xname if xt == "disease" else yname
                if dname in extra_target_names:
                    pname = (yname if xt == "disease" else xname).strip().upper()
                    disease_genes_by_name[dname].add(pname)

        for rel_name, store in (
            ("indication", indications_by_name),
            ("contraindication", contraindications_by_name),
        ):
            sub = chunk[chunk["relation"] == rel_name]
            if len(sub) > 0:
                for xt, xid, xname, yt, yid, yname in zip(
                    sub["x_type"].astype(str),
                    sub["x_id"].astype(str),
                    sub["x_name"].astype(str),
                    sub["y_type"].astype(str),
                    sub["y_id"].astype(str),
                    sub["y_name"].astype(str),
                ):
                    dname = xname if xt == "disease" else yname
                    if dname in extra_target_names:
                        did = yid if xt == "disease" else xid
                        drug_nm = (yname if xt == "disease" else xname).strip()
                        store[dname].add((did, drug_nm))

        dd = chunk[chunk["relation"] == "drug_drug"]
        if len(dd) > 0:
            total_ddi_rows += len(dd)
            for xid, yid, disp in zip(
                dd["x_id"].astype(str),
                dd["y_id"].astype(str),
                dd["display_relation"].astype(str),
            ):
                pair_key = (xid, yid) if xid <= yid else (yid, xid)
                if pair_key not in ddi_lookup:
                    ddi_lookup[pair_key] = disp.strip()

    gc.collect()

    cache_dir.mkdir(parents=True, exist_ok=True)
    ddi_tsv_path = cache_dir / "primekg_ddi_lookup.tsv.gz"
    if not ddi_tsv_path.exists():
        with gzip.open(ddi_tsv_path, "wt", encoding="utf-8") as gz:
            gz.write("drug_id_a\tdrug_id_b\tprimekg_display_relation\n")
            for (a, b), disp in ddi_lookup.items():
                gz.write(f"{a}\t{b}\t{disp}\n")

    print(
        f"PrimeKG loaded in {time.time() - t0:.1f}s | "
        f"drugs={len(id_to_drug_name):,} | drug_protein drugs={len(drug_to_proteins):,} | "
        f"PPI nodes={ppi_graph.number_of_nodes():,}, edges={ppi_graph.number_of_edges():,} | "
        f"DDI rows isolated={total_ddi_rows:,} ({len(ddi_lookup):,} unique pairs)"
    )

    return {
        "kg_drug_exact": kg_drug_exact,
        "kg_drug_lower": kg_drug_lower,
        "id_to_drug_name": id_to_drug_name,
        "drug_to_proteins": drug_to_proteins,
        "protein_upper_map": protein_upper_map,
        "ppi_graph": ppi_graph,
        "ddi_lookup": ddi_lookup,
        "total_ddi_rows": total_ddi_rows,
        "disease_genes_by_name": disease_genes_by_name,
        "indications_by_name": indications_by_name,
        "contraindications_by_name": contraindications_by_name,
    }


def map_clean_pairs(
    clean_rows: list[dict[str, Any]], kg: dict[str, Any]
) -> list[dict[str, Any]]:
    """Attach canonical PrimeKG DrugBank IDs and normalized pair metadata."""
    mapped_pairs: list[dict[str, Any]] = []
    kg_exact = kg["kg_drug_exact"]
    kg_lower = kg["kg_drug_lower"]
    id_to_name = kg["id_to_drug_name"]

    for idx, row in enumerate(clean_rows, start=1):
        drug_a = str(row["drug_a"]).strip()
        drug_b = str(row["drug_b"]).strip()
        id_a, name_a, _ = map_drug_to_primekg(drug_a, kg_exact, kg_lower)
        id_b, name_b, _ = map_drug_to_primekg(drug_b, kg_exact, kg_lower)

        if (id_a is None or id_b is None) and row.get("reviewer_note"):
            m = re.search(r"\((DB\d+)\s*\+\s*(DB\d+)\)", str(row["reviewer_note"]))
            if m:
                id_a = id_a or m.group(1)
                id_b = id_b or m.group(2)
                name_a = name_a or id_to_name.get(id_a, drug_a)
                name_b = name_b or id_to_name.get(id_b, drug_b)

        if id_a is None or id_b is None:
            print(
                f"WARNING: Skipping row_id={row.get('row_id')} ({drug_a} + {drug_b}) — "
                "could not resolve DrugBank ID in kg.csv."
            )
            continue

        mapped_pairs.append(
            {
                "pair_id": f"PAIR_{idx:03d}",
                "row_id": int(row.get("row_id", idx)),
                "drug_a": drug_a,
                "drug_b": drug_b,
                "id_a": id_a,
                "id_b": id_b,
                "kg_name_a": name_a or drug_a,
                "kg_name_b": name_b or drug_b,
                "ground_truth": str(row["original_label"]).strip(),
                "pmid": str(row.get("pmid", "")).strip(),
                "pair_source": "Audited Coated-LLM Literature",
            }
        )
    return mapped_pairs


def build_primekg_disease_pairs(
    primekg_disease_name: str,
    prefix: str,
    kg: dict[str, Any],
    ppi_lcc_nodes: set[str],
    n_pos: int = PRIMEKG_COHORT_POS,
    n_neg: int = PRIMEKG_COHORT_NEG,
) -> list[dict[str, Any]]:
    """
    Deterministically build candidate drug pairs for Parkinson's & T2D directly
    from PrimeKG `indication` and `contraindication` edges:
      - Positive pairs: distinct indicated drugs with disjoint/diverse primary targets.
      - Negative pairs: an indicated drug paired with a contraindicated drug.
    """
    d2p = kg["drug_to_proteins"]
    ind_pool = [
        (did, nm, set(d2p.get(did, {}).keys()) & ppi_lcc_nodes)
        for did, nm in sorted(kg["indications_by_name"].get(primekg_disease_name, set()))
        if len(set(d2p.get(did, {}).keys()) & ppi_lcc_nodes) >= 2
    ]
    con_pool = [
        (did, nm, set(d2p.get(did, {}).keys()) & ppi_lcc_nodes)
        for did, nm in sorted(kg["contraindications_by_name"].get(primekg_disease_name, set()))
        if len(set(d2p.get(did, {}).keys()) & ppi_lcc_nodes) >= 2
    ]

    # Sort indications by target count descending for rich mechanism coverage
    ind_pool.sort(key=lambda x: (-len(x[2]), x[1]))
    con_pool.sort(key=lambda x: (-len(x[2]), x[1]))

    # Select diverse Positive pairs (prefer low Jaccard target overlap across different drugs)
    pos_candidates: list[tuple[float, int, tuple, tuple]] = []
    top_ind = ind_pool[:16]
    for i in range(len(top_ind)):
        for j in range(i + 1, len(top_ind)):
            a, b = top_ind[i], top_ind[j]
            inter = len(a[2] & b[2])
            union = max(1, len(a[2] | b[2]))
            jaccard = inter / union
            pos_candidates.append((jaccard, -(len(a[2]) + len(b[2])), a, b))
    pos_candidates.sort(key=lambda x: (x[0], x[1], x[2][1], x[3][1]))

    selected_pairs: list[dict[str, Any]] = []
    drug_usage: Counter[str] = Counter()
    pair_num = 1

    for _, _, a, b in pos_candidates:
        if len(selected_pairs) >= n_pos:
            break
        if drug_usage[a[0]] >= 2 or drug_usage[b[0]] >= 2:
            continue
        drug_usage[a[0]] += 1
        drug_usage[b[0]] += 1
        selected_pairs.append(
            {
                "pair_id": f"{prefix}_{pair_num:03d}",
                "row_id": pair_num,
                "drug_a": a[1],
                "drug_b": b[1],
                "id_a": a[0],
                "id_b": b[0],
                "kg_name_a": a[1],
                "kg_name_b": b[1],
                "ground_truth": "Positive",
                "pmid": "",
                "pair_source": "PrimeKG Indication + Indication",
            }
        )
        pair_num += 1

    # Select Negative pairs: indicated drug + contraindicated drug
    neg_count = 0
    for idx_n in range(min(n_neg, len(ind_pool), len(con_pool))):
        a = ind_pool[idx_n]
        b = con_pool[idx_n]
        if a[0] == b[0]:
            continue
        selected_pairs.append(
            {
                "pair_id": f"{prefix}_{pair_num:03d}",
                "row_id": pair_num,
                "drug_a": a[1],
                "drug_b": b[1],
                "id_a": a[0],
                "id_b": b[0],
                "kg_name_a": a[1],
                "kg_name_b": b[1],
                "ground_truth": "Negative",
                "pmid": "",
                "pair_source": "PrimeKG Indication + Contraindication",
            }
        )
        pair_num += 1
        neg_count += 1

    return selected_pairs


# =============================================================================
# STEP 2: NETWORK-MEDICINE GRAPH MATH (AGENT 3 PART A)
# =============================================================================
def build_degree_bins(
    ppi_lcc: nx.Graph, min_bin_size: int = 100
) -> tuple[list[list[str]], dict[str, int]]:
    """Build Guney et al. (2016) / Cheng et al. (2019) degree-preserving bins."""
    deg_to_nodes: dict[int, list[str]] = defaultdict(list)
    for node, deg in ppi_lcc.degree():
        deg_to_nodes[deg].append(node)

    bins: list[list[str]] = []
    node_to_bin: dict[str, int] = {}
    cur_bin: list[str] = []

    for deg in sorted(deg_to_nodes.keys()):
        cur_bin.extend(deg_to_nodes[deg])
        if len(cur_bin) >= min_bin_size:
            b_idx = len(bins)
            bins.append(cur_bin)
            for n in cur_bin:
                node_to_bin[n] = b_idx
            cur_bin = []

    if cur_bin:
        if bins:
            bins[-1].extend(cur_bin)
            b_idx = len(bins) - 1
            for n in cur_bin:
                node_to_bin[n] = b_idx
        else:
            bins.append(cur_bin)
            for n in cur_bin:
                node_to_bin[n] = 0

    return bins, node_to_bin


def compute_shortest_distances_to_disease(
    ppi_lcc: nx.Graph, disease_genes_lcc: set[str]
) -> dict[str, int]:
    """Multi-source BFS on the PPI LCC from the disease module S."""
    dist_to_S: dict[str, int] = {g: 0 for g in disease_genes_lcc}
    q = deque(disease_genes_lcc)
    while q:
        u = q.popleft()
        du = dist_to_S[u]
        for v in ppi_lcc.neighbors(u):
            if v not in dist_to_S:
                dist_to_S[v] = du + 1
                q.append(v)
    return dist_to_S


def compute_drug_proximity_z(
    targets: set[str],
    dist_to_S: dict[str, int],
    bin_dist_arrays: list[np.ndarray],
    node_to_bin: dict[str, int],
    n_null_samples: int,
    rng: np.random.Generator,
) -> tuple[float | None, float, int]:
    """Compute closest proximity d(T, S) and degree-matched null z-score."""
    t_lcc = [t for t in targets if t in dist_to_S]
    if not t_lcc:
        return None, 0.0, 0

    d_obs = float(np.mean([dist_to_S[t] for t in t_lcc]))
    bin_counts = Counter(node_to_bin[t] for t in t_lcc)
    null_sums = np.zeros(n_null_samples, dtype=np.float64)

    for b_idx, cnt in bin_counts.items():
        arr = bin_dist_arrays[b_idx]
        pool_size = len(arr)
        if cnt == 1:
            idx = rng.integers(0, pool_size, size=n_null_samples)
            null_sums += arr[idx]
        else:
            take = min(cnt, pool_size)
            for s_i in range(n_null_samples):
                null_sums[s_i] += arr[
                    rng.choice(pool_size, size=take, replace=False)
                ].sum()

    null_means = null_sums / len(t_lcc)
    mu = float(np.mean(null_means))
    sigma = float(np.std(null_means))
    z = (d_obs - mu) / sigma if sigma > 1e-12 else 0.0
    return d_obs, float(z), len(t_lcc)


def compute_separation_sab(
    targets_a: list[str],
    targets_b: list[str],
    target_row_map: dict[str, int],
    dist_matrix: np.ndarray,
    node_to_idx: dict[str, int],
) -> float:
    """Compute Cheng et al. (2019) network separation s_AB = d_AB - (d_AA + d_BB)/2."""
    if not targets_a or not targets_b:
        return 0.0

    def within_mean(ts: list[str]) -> float:
        if len(ts) <= 1:
            return 0.0
        idxs = [node_to_idx[t] for t in ts]
        vals = []
        for i, u in enumerate(ts):
            row = dist_matrix[target_row_map[u]]
            other_dists = [float(row[idxs[j]]) for j in range(len(ts)) if j != i]
            vals.append(min(other_dists))
        return float(np.mean(vals))

    d_aa = within_mean(targets_a)
    d_bb = within_mean(targets_b)

    idx_a = [node_to_idx[t] for t in targets_a]
    idx_b = [node_to_idx[t] for t in targets_b]

    cross_vals: list[float] = []
    for a in targets_a:
        row = dist_matrix[target_row_map[a]]
        cross_vals.append(min(float(row[vb]) for vb in idx_b))
    for b in targets_b:
        row = dist_matrix[target_row_map[b]]
        cross_vals.append(min(float(row[va]) for va in idx_a))

    d_ab = float(np.mean(cross_vals))
    return float(d_ab - (d_aa + d_bb) / 2.0)


def extract_pair_subgraph(
    pair: dict[str, Any],
    drug_to_proteins: dict[str, dict[str, set[str]]],
    ppi_lcc: nx.Graph,
    dist_to_S: dict[str, int],
    disease_genes_upper: set[str],
    target_row_map: dict[str, int],
    dist_matrix: np.ndarray,
    node_to_idx: dict[str, int],
) -> dict[str, list[dict[str, str]]]:
    """Build a concise real PrimeKG shortest-path subgraph linking Drug A & B to S."""
    drug_a, drug_b = pair["drug_a"], pair["drug_b"]
    id_a, id_b = pair["id_a"], pair["id_b"]

    node_types: dict[str, str] = {drug_a: "drug", drug_b: "drug"}
    dp_edges: set[tuple[str, str]] = set()
    ppi_edges: set[tuple[str, str]] = set()

    def protein_node_type(prot: str) -> str:
        return "ad_gene" if prot.upper() in disease_genes_upper else "target"

    def find_nearest_disease_path(start_prot: str) -> list[str]:
        if start_prot.upper() in disease_genes_upper:
            return [start_prot]
        parent: dict[str, str | None] = {start_prot: None}
        dq = deque([start_prot])
        target_gene: str | None = None
        while dq:
            u = dq.popleft()
            if u.upper() in disease_genes_upper:
                target_gene = u
                break
            for v in ppi_lcc.neighbors(u):
                if v not in parent:
                    parent[v] = u
                    dq.append(v)
        if target_gene is None:
            return [start_prot]
        path = []
        cur: str | None = target_gene
        while cur is not None:
            path.append(cur)
            cur = parent[cur]
        path.reverse()
        return path

    selected_targets: dict[str, list[str]] = {}
    for d_label, did in ((drug_a, id_a), (drug_b, id_b)):
        prot_dict = drug_to_proteins.get(did, {})
        all_prots = sorted(prot_dict.keys())
        in_lcc = [p for p in all_prots if p in dist_to_S]
        if in_lcc:
            in_lcc.sort(
                key=lambda p: (
                    0 if "target" in prot_dict.get(p, set()) else 1,
                    dist_to_S[p],
                    ppi_lcc.degree(p),
                    p,
                )
            )
            chosen = in_lcc[:2]
            selected_targets[d_label] = chosen
            for t in chosen:
                dp_edges.add((d_label, t))
                path = find_nearest_disease_path(t)
                for p in path:
                    if p not in node_types:
                        node_types[p] = protein_node_type(p)
                for u, v in zip(path, path[1:]):
                    e_key = (u, v) if u <= v else (v, u)
                    ppi_edges.add(e_key)
        elif all_prots:
            selected_targets[d_label] = []
            for t in all_prots[:2]:
                dp_edges.add((d_label, t))
                if t not in node_types:
                    node_types[t] = protein_node_type(t)
        else:
            selected_targets[d_label] = []

    ta_sel = selected_targets.get(drug_a, [])
    tb_sel = selected_targets.get(drug_b, [])
    if ta_sel and tb_sel:
        best_pair: tuple[int, str, str] | None = None
        for ta in ta_sel:
            row = dist_matrix[target_row_map[ta]]
            for tb in tb_sel:
                d_val = int(row[node_to_idx[tb]])
                if best_pair is None or d_val < best_pair[0]:
                    best_pair = (d_val, ta, tb)
        if best_pair is not None and 0 < best_pair[0] <= 4:
            bridge = nx.shortest_path(ppi_lcc, best_pair[1], best_pair[2])
            for p in bridge:
                if p not in node_types:
                    node_types[p] = protein_node_type(p)
            for u, v in zip(bridge, bridge[1:]):
                e_key = (u, v) if u <= v else (v, u)
                ppi_edges.add(e_key)

    nodes = [{"id": nid, "type": ntype} for nid, ntype in node_types.items()]
    edges = [
        {"source": src, "target": tgt, "relation": "drug_protein"}
        for src, tgt in sorted(dp_edges)
    ] + [
        {"source": u, "target": v, "relation": "protein_protein"}
        for u, v in sorted(ppi_edges)
    ]
    return {"nodes": nodes, "edges": edges}


def compute_all_network_metrics(
    mapped_pairs: list[dict[str, Any]],
    kg: dict[str, Any],
    disease_genes_upper: set[str],
    n_null_samples: int,
    ppi_context: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, int]], int]:
    """Compute proximity z-scores, s_AB, shortest paths, and subgraphs for one disease."""
    t0 = time.time()
    ppi_lcc: nx.Graph = ppi_context["ppi_lcc"]
    lcc_nodes: set[str] = ppi_context["lcc_nodes"]
    bins: list[list[str]] = ppi_context["bins"]
    node_to_bin: dict[str, int] = ppi_context["node_to_bin"]
    node_list: list[str] = ppi_context["node_list"]
    node_to_idx: dict[str, int] = ppi_context["node_to_idx"]
    adj_csr = ppi_context["adj_csr"]

    drug_to_proteins: dict[str, dict[str, set[str]]] = kg["drug_to_proteins"]
    ddi_lookup: dict[tuple[str, str], str] = kg["ddi_lookup"]

    disease_genes_lcc = {
        kg["protein_upper_map"][g]
        for g in disease_genes_upper
        if g in kg["protein_upper_map"] and kg["protein_upper_map"][g] in lcc_nodes
    }
    if not disease_genes_lcc:
        raise ValueError("Zero disease genes matched PrimeKG PPI LCC.")

    dist_to_S = compute_shortest_distances_to_disease(ppi_lcc, disease_genes_lcc)
    bin_dist_arrays = [
        np.array([dist_to_S[n] for n in b], dtype=np.float32) for b in bins
    ]

    all_pair_targets: set[str] = set()
    for p in mapped_pairs:
        all_pair_targets |= set(drug_to_proteins.get(p["id_a"], {}).keys()) & lcc_nodes
        all_pair_targets |= set(drug_to_proteins.get(p["id_b"], {}).keys()) & lcc_nodes

    sorted_targets = sorted(all_pair_targets)
    target_row_map = {t: i for i, t in enumerate(sorted_targets)}
    target_indices = [node_to_idx[t] for t in sorted_targets]

    dist_matrix = shortest_path(
        adj_csr, directed=False, unweighted=True, indices=target_indices
    )

    rng = np.random.default_rng(SEED)
    drug_z_cache: dict[str, tuple[float | None, float, int]] = {}
    for p in mapped_pairs:
        for did in (p["id_a"], p["id_b"]):
            if did not in drug_z_cache:
                t_set = set(drug_to_proteins.get(did, {}).keys())
                drug_z_cache[did] = compute_drug_proximity_z(
                    t_set, dist_to_S, bin_dist_arrays, node_to_bin, n_null_samples, rng
                )

    pair_metrics: dict[str, dict[str, Any]] = {}
    pos_sp_counts: Counter[int] = Counter()
    neg_sp_counts: Counter[int] = Counter()
    null_sp_counts: Counter[int] = Counter()

    for p in mapped_pairs:
        pid = p["pair_id"]
        id_a, id_b = p["id_a"], p["id_b"]
        ta_set = set(drug_to_proteins.get(id_a, {}).keys())
        tb_set = set(drug_to_proteins.get(id_b, {}).keys())
        ta_lcc = [t for t in sorted(ta_set) if t in lcc_nodes]
        tb_lcc = [t for t in sorted(tb_set) if t in lcc_nodes]

        d_a, z_a, n_a = drug_z_cache[id_a]
        d_b, z_b, n_b = drug_z_cache[id_b]
        sab = compute_separation_sab(
            ta_lcc, tb_lcc, target_row_map, dist_matrix, node_to_idx
        )

        reach = [1 + dist_to_S[t] for t in (ta_lcc + tb_lcc)]
        sp_len = int(min(reach)) if reach else 0
        pair_z = float(max(z_a, z_b)) if (n_a > 0 and n_b > 0) else 0.0

        ddi_key = (id_a, id_b) if id_a <= id_b else (id_b, id_a)
        ddi_disp = ddi_lookup.get(ddi_key)
        has_ddi = ddi_disp is not None
        warning_text = DDI_WARNING_TEMPLATE.format(disp=ddi_disp) if has_ddi else ""

        subgraph = extract_pair_subgraph(
            p,
            drug_to_proteins,
            ppi_lcc,
            dist_to_S,
            disease_genes_upper,
            target_row_map,
            dist_matrix,
            node_to_idx,
        )

        if p["ground_truth"] == "Positive":
            pos_sp_counts[sp_len] += 1
        else:
            neg_sp_counts[sp_len] += 1

        bin_counts_pair = Counter(node_to_bin[t] for t in (ta_lcc + tb_lcc))
        if not bin_counts_pair:
            null_sp_counts[0] += n_null_samples
        else:
            for _ in range(n_null_samples):
                rand_min = 999
                for b_idx, cnt in bin_counts_pair.items():
                    arr = bin_dist_arrays[b_idx]
                    idx = rng.integers(0, len(arr), size=cnt)
                    d_min = int(arr[idx].min())
                    if 1 + d_min < rand_min:
                        rand_min = 1 + d_min
                null_sp_counts[rand_min] += 1

        pair_metrics[pid] = {
            "d_a": d_a,
            "d_b": d_b,
            "n_targets_a": n_a,
            "n_targets_b": n_b,
            "network_metrics": {
                "proximity_z_a": round(float(z_a), 4),
                "proximity_z_b": round(float(z_b), 4),
                "separation_sab": round(float(sab), 4),
                "shortest_path_length": sp_len,
            },
            "pair_proximity_z": round(pair_z, 4),
            "ddi_flag": {
                "has_primekg_ddi_edge": has_ddi,
                "warning_text": warning_text,
            },
            "subgraph": subgraph,
        }

    del dist_matrix
    gc.collect()

    all_sp_bins = sorted(
        set(pos_sp_counts.keys()) | set(neg_sp_counts.keys()) | set(null_sp_counts.keys())
    )
    total_null_draws = max(1, sum(null_sp_counts.values()))
    n_pairs = len(mapped_pairs)
    raw_path_summary = [
        {
            "path_length": int(sp_bin),
            "positive_count": int(pos_sp_counts.get(sp_bin, 0)),
            "negative_count": int(neg_sp_counts.get(sp_bin, 0)),
            "random_null_count": int(
                round((null_sp_counts.get(sp_bin, 0) / total_null_draws) * n_pairs)
            ),
        }
        for sp_bin in all_sp_bins
    ]

    print(
        f"Graph math done ({len(mapped_pairs)} pairs, {len(disease_genes_lcc)}/{len(disease_genes_upper)} "
        f"genes in LCC, {n_null_samples} null draws) in {time.time() - t0:.1f}s"
    )
    return pair_metrics, raw_path_summary, len(disease_genes_lcc)


# =============================================================================
# STEP 3: GROQ API CLIENT + AGENTS 1, 2, 4 (RATE-LIMITED & CACHED)
# =============================================================================
class GroqRunner:
    """
    Free Groq OpenAI-compatible API runner with:
      - `groq_cache.json` thread-safe atomic disk persistence per call
      - Multi-key pool support (`GROQ_API_KEYS` / comma-separated keys) with
        independent per-key rate-limit spacing (< 8,000 TPM per org key)
      - HTTP 429 auto-retry respecting `retry-after` header & daily-limit failover
    """

    def __init__(
        self,
        api_key: str | list[str],
        cache_path: Path,
        min_interval_sec: float = MIN_CALL_INTERVAL_SEC,
    ) -> None:
        raw_keys = (
            re.split(r"[,\s;]+", api_key.strip())
            if isinstance(api_key, str)
            else list(api_key)
        )
        keys: list[str] = []
        seen_k: set[str] = set()
        for k in raw_keys:
            ks = str(k or "").strip()
            if ks and ks not in seen_k:
                seen_k.add(ks)
                keys.append(ks)
        if not keys:
            raise RuntimeError(
                "GROQ_API_KEY / GROQ_API_KEYS environment variable is not set. "
                "Export GROQ_API_KEY='gsk_...' or run with --kg-precompute-only / --test-graph-only."
            )
        self.api_keys: list[str] = keys
        self.api_key = keys[0]
        self.cache_path = cache_path
        self.min_interval_sec = float(min_interval_sec)
        self._key_locks = [threading.Lock() for _ in keys]
        self._last_call_ts = [0.0 for _ in keys]
        self._exhausted_slots: set[int] = set()
        self._rr_lock = threading.Lock()
        self._rr_idx = 0
        self._cache_lock = threading.Lock()
        self.cache: dict[str, Any] = {}
        try:
            import certifi
            self.ssl_context: ssl.SSLContext | None = ssl.create_default_context(
                cafile=certifi.where()
            )
        except ImportError:
            self.ssl_context = None

        if cache_path.exists():
            try:
                loaded = json.loads(cache_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self.cache = loaded
                    print(f"Loaded {len(self.cache)} cached Groq responses from {cache_path}")
            except json.JSONDecodeError:
                print(f"WARNING: Could not parse {cache_path}; starting fresh cache.")
        if len(self.api_keys) > 1:
            print(f"GroqRunner initialized with {len(self.api_keys)} independent API keys (parallel mode).")

    def _save_cache(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.cache_path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        tmp_path.write_text(json.dumps(self.cache, indent=2), encoding="utf-8")
        for _ in range(5):
            try:
                os.replace(tmp_path, self.cache_path)
                return
            except PermissionError:
                time.sleep(0.05)
        os.replace(tmp_path, self.cache_path)

    @staticmethod
    def _make_key(
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
        pass_idx: int = 0,
    ) -> str:
        # Preserve legacy groq-v1.1 cache keys for deterministic temp=0, pass 0 Advocate/Skeptic calls
        ver = "groq-v1.1" if (temperature == 0.0 and pass_idx == 0) else PROMPT_VERSION
        extra = f"|t={temperature:.2f}|p={pass_idx}" if (temperature > 0.0 or pass_idx > 0) else ""
        raw = f"{ver}|{model}|{system_prompt}|{user_prompt}{extra}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _next_key_slot(self, preferred: int | None = None) -> int:
        with self._rr_lock:
            n = len(self.api_keys)
            if preferred is not None and (0 <= preferred < n) and preferred not in self._exhausted_slots:
                return preferred
            for _ in range(n):
                slot = self._rr_idx % n
                self._rr_idx += 1
                if slot not in self._exhausted_slots:
                    return slot
            # Reset exhausted set if all were flagged so caller gets a clean retry/error
            return 0

    def _wait_rate_limit(self, slot: int) -> None:
        last_ts = self._last_call_ts[slot]
        if last_ts > 0:
            elapsed = time.time() - last_ts
            if elapsed < self.min_interval_sec:
                time.sleep(self.min_interval_sec - elapsed)

    def _post_chat(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 420,
        temperature: float = 0.0,
        use_reasoning_low: bool = True,
        use_json_format: bool = True,
        preferred_slot: int | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": float(temperature),
            "max_tokens": max_tokens,
        }
        if use_reasoning_low:
            payload["reasoning_effort"] = "low"
        if use_json_format:
            payload["response_format"] = {"type": "json_object"}

        body = json.dumps(payload).encode("utf-8")

        for attempt in range(1, MAX_RETRIES_429 + 1):
            slot = self._next_key_slot(preferred_slot)
            key_val = self.api_keys[slot]
            with self._key_locks[slot]:
                self._wait_rate_limit(slot)
                req = urllib.request.Request(
                    GROQ_API_URL,
                    data=body,
                    method="POST",
                    headers={
                        "Authorization": f"Bearer {key_val}",
                        "Content-Type": "application/json",
                        "User-Agent": "AD-Combo-Verifier/1.0",
                    },
                )
                try:
                    self._last_call_ts[slot] = time.time()
                    with urllib.request.urlopen(
                        req, timeout=60, context=self.ssl_context
                    ) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    choices = data.get("choices") or []
                    if not choices:
                        return ""
                    msg = choices[0].get("message") or {}
                    return str(msg.get("content") or "").strip()
                except urllib.error.HTTPError as err:
                    err_body = ""
                    try:
                        err_body = err.read().decode("utf-8", errors="replace")
                    except Exception:
                        pass
                    if err.code == 429:
                        low_body = err_body.lower()
                        if (
                            ("per day" in low_body or "rpd" in low_body or "tpd" in low_body)
                            and len(self.api_keys) > 1
                        ):
                            with self._rr_lock:
                                self._exhausted_slots.add(slot)
                                remaining = len(self.api_keys) - len(self._exhausted_slots)
                            print(
                                f"  [Groq key#{slot + 1} daily cap reached] Failing over ({remaining} keys left)..."
                            )
                            preferred_slot = None
                            if remaining > 0:
                                continue
                        retry_hdr = err.headers.get("retry-after") or err.headers.get("Retry-After")
                        try:
                            wait_s = max(float(retry_hdr) + 0.5, self.min_interval_sec)
                        except (TypeError, ValueError):
                            wait_s = min(60.0, self.min_interval_sec * (2 ** min(attempt, 4)))
                        print(
                            f"  [Groq key#{slot + 1} 429] Attempt {attempt}/{MAX_RETRIES_429}: "
                            f"sleeping {wait_s:.1f}s (retry-after={retry_hdr})..."
                        )
                        time.sleep(wait_s)
                        continue
                    if err.code == 400 and (use_reasoning_low or use_json_format):
                        # Retry without optional GPT-OSS / JSON-mode fields if rejected
                        return self._post_chat(
                            model,
                            system_prompt,
                            user_prompt,
                            max_tokens=max_tokens,
                            temperature=temperature,
                            use_reasoning_low=False,
                            use_json_format=False,
                            preferred_slot=slot,
                        )
                    if err.code in {500, 502, 503, 504} and attempt < MAX_RETRIES_429:
                        wait_s = self.min_interval_sec * attempt
                        print(f"  [Groq key#{slot + 1} HTTP {err.code}] Retrying in {wait_s:.1f}s...")
                        time.sleep(wait_s)
                        continue
                    raise RuntimeError(f"Groq HTTP {err.code}: {err_body[:300]}") from err
                except (urllib.error.URLError, TimeoutError) as err:
                    if attempt < MAX_RETRIES_429:
                        wait_s = self.min_interval_sec * attempt
                        print(f"  [Groq key#{slot + 1} network error: {err}] Retrying in {wait_s:.1f}s...")
                        time.sleep(wait_s)
                        continue
                    raise

        raise RuntimeError(f"Groq API exhausted {MAX_RETRIES_429} retries on 429/transient errors.")

    def generate_json(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        meta: dict[str, Any],
        max_tokens: int = 420,
        temperature: float = 0.0,
        pass_idx: int = 0,
        preferred_slot: int | None = None,
    ) -> dict[str, Any]:
        key = self._make_key(
            model,
            system_prompt,
            user_prompt,
            temperature=temperature,
            pass_idx=pass_idx,
        )
        with self._cache_lock:
            cached = self.cache.get(key)
            if isinstance(cached, dict) and isinstance(cached.get("parsed"), dict):
                return cached["parsed"]

        raw = self._post_chat(
            model,
            system_prompt,
            user_prompt,
            max_tokens=max_tokens,
            temperature=temperature,
            preferred_slot=preferred_slot,
        )
        parsed = extract_json_object(raw)
        if parsed is None:
            parsed = {"_raw_fallback": raw}

        with self._cache_lock:
            self.cache[key] = {
                "model": model,
                "meta": meta,
                "raw": raw,
                "parsed": parsed,
            }
            self._save_cache()
        return parsed


def extract_json_object(text: str) -> dict[str, Any] | None:
    """Parse a JSON object cleanly from LLM output, stripping fences if present."""
    if not text:
        return None
    cleaned = text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass

    start = cleaned.find("{")
    if start == -1:
        return None
    depth = 0
    in_str = False
    escape = False
    for idx in range(start, len(cleaned)):
        ch = cleaned[idx]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = cleaned[start : idx + 1]
                    try:
                        obj = json.loads(candidate)
                        if isinstance(obj, dict):
                            return obj
                    except json.JSONDecodeError:
                        return None
    return None


def normalize_claims_list(
    raw_claims: Any, fallback_subj: str, fallback_obj: str
) -> list[dict[str, str]]:
    """Normalize Advocate/Skeptic triples to 2-3 valid (subject, relation, object) dicts."""
    clean: list[dict[str, str]] = []
    if isinstance(raw_claims, list):
        for item in raw_claims:
            if not isinstance(item, dict):
                continue
            subj = str(item.get("subject", "")).strip()
            rel = str(item.get("relation", "")).strip()
            obj = str(item.get("object", "")).strip()
            if subj and rel and obj:
                clean.append({"subject": subj, "relation": rel, "object": obj})
    if not clean:
        clean.append(
            {
                "subject": fallback_subj,
                "relation": "modulates_pathway_with",
                "object": fallback_obj,
            }
        )
    return clean[:3]


def normalize_verdict(raw_verdict: dict[str, Any], default_rationale: str) -> dict[str, Any]:
    """Normalize single Judge pass to {'label', 'confidence', 'p_positive', 'rationale'}."""
    p_pos = raw_verdict.get("p_positive")
    try:
        p_pos = float(p_pos) if p_pos is not None else None
    except (TypeError, ValueError):
        p_pos = None
    if p_pos is not None and 0.0 <= p_pos <= 1.0:
        p_pos = round(float(np.clip(p_pos, 0.01, 0.99)), 4)
        label = "Positive" if p_pos >= 0.5 else "Negative"
        conf = round(max(p_pos, 1.0 - p_pos), 4)
        rationale = str(raw_verdict.get("rationale", "")).strip() or default_rationale
        return {"label": label, "confidence": conf, "p_positive": p_pos, "rationale": rationale}

    raw_lbl = str(raw_verdict.get("label", "Positive")).strip().lower()
    label = (
        "Positive"
        if raw_lbl.startswith("pos") or raw_lbl in {"yes", "true", "1"}
        else "Negative"
    )
    try:
        conf = float(raw_verdict.get("confidence", 0.65))
    except (TypeError, ValueError):
        conf = 0.65
    if conf < 0.5:
        conf = max(0.50, 1.0 - conf)
    conf = round(float(np.clip(conf, 0.50, 0.99)), 4)
    p_pos = conf if label == "Positive" else round(1.0 - conf, 4)
    rationale = str(raw_verdict.get("rationale", "")).strip() or default_rationale
    return {"label": label, "confidence": conf, "p_positive": p_pos, "rationale": rationale}


def aggregate_judge_passes(
    pass_verdicts: list[dict[str, Any]], default_rationale: str
) -> dict[str, Any]:
    """Average p_positive across N stochastic Judge passes (temperature=0.3)."""
    p_list = [round(float(v["p_positive"]), 4) for v in pass_verdicts]
    mean_p = round(float(np.clip(np.mean(p_list), 0.01, 0.99)), 4)
    label = "Positive" if mean_p >= 0.5 else "Negative"
    conf = round(max(mean_p, 1.0 - mean_p), 4)
    best_v = min(pass_verdicts, key=lambda v: abs(float(v["p_positive"]) - mean_p))
    rationale = best_v.get("rationale") or default_rationale
    return {
        "label": label,
        "confidence": conf,
        "p_positive": mean_p,
        "p_positive_passes": p_list,
        "rationale": rationale,
    }


def _short_text(text: str, max_chars: int = 180) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s if len(s) <= max_chars else s[: max_chars - 3].rstrip() + "..."


def run_memorization_probe(
    groq: GroqRunner,
    model: str,
    drug_a: str,
    drug_b: str,
    disease_name: str,
    pair_id: str,
) -> dict[str, Any]:
    sys_prompt = (
        "Literature audit assistant. Answer honestly if you recall a published study "
        "for this pair from pre-training memory. Never guess. Output strict JSON."
    )
    user_prompt = (
        f"Do you specifically recall a published study and outcome for "
        f"{drug_a} + {drug_b} in {disease_name}? "
        f'JSON: {{"recalled": true/false, "recalled_outcome": "Positive|Negative|Unknown"}}'
    )
    res = groq.generate_json(
        model,
        sys_prompt,
        user_prompt,
        meta={"pair_id": pair_id, "role": "probe", "disease": disease_name},
        max_tokens=300,
    )
    rec = res.get("recalled", False)
    recalled = rec.strip().lower() in {"true", "yes", "1"} if isinstance(rec, str) else bool(rec)
    return {"recalled": recalled}


def run_advocate_agent(
    groq: GroqRunner,
    model: str,
    drug_a: str,
    drug_b: str,
    disease_name: str,
    pair_id: str,
) -> dict[str, Any]:
    sys_prompt = (
        f"Agent 1 (Advocate) pharmacologist. Argue why {drug_a} + {drug_b} may treat "
        f"{disease_name} using drug names and official HGNC gene symbols. JSON only."
    )
    user_prompt = (
        f"Give 2-3 mechanistic triples (drug->gene or gene->gene) supporting {drug_a} + {drug_b} "
        f"in {disease_name}. No drug-drug triples. "
        f'JSON: {{"summary":"<=2 sentences","claims":[{{"subject":"...","relation":"inhibits|activates|targets|interacts_with","object":"HGNC_GENE"}}]}}'
    )
    res = groq.generate_json(
        model,
        sys_prompt,
        user_prompt,
        meta={"pair_id": pair_id, "role": "advocate", "disease": disease_name},
        max_tokens=550,
    )
    summary = str(res.get("summary") or res.get("argument_summary") or "").strip()
    return {
        "argument_summary": summary
        or f"Mechanistic synergy proposed between {drug_a} and {drug_b} in {disease_name}.",
        "claims": normalize_claims_list(res.get("claims"), drug_a, drug_b),
    }


def run_skeptic_agent(
    groq: GroqRunner,
    model: str,
    drug_a: str,
    drug_b: str,
    disease_name: str,
    pair_id: str,
) -> dict[str, Any]:
    sys_prompt = (
        f"Agent 2 (Skeptic) pharmacologist. Challenge why {drug_a} + {drug_b} may fail in "
        f"{disease_name} (antagonism, redundancy, off-target). Use drug names and HGNC symbols. JSON only."
    )
    user_prompt = (
        f"Give 2-3 critical triples challenging {drug_a} + {drug_b} in {disease_name}. "
        f"Allowed relations: inhibits, activates, targets, interacts_with, does_not_target, does_not_interact_with. "
        f'JSON: {{"summary":"<=2 sentences","claims":[{{"subject":"...","relation":"...","object":"..."}}]}}'
    )
    res = groq.generate_json(
        model,
        sys_prompt,
        user_prompt,
        meta={"pair_id": pair_id, "role": "skeptic", "disease": disease_name},
        max_tokens=550,
    )
    summary = str(res.get("summary") or res.get("argument_summary") or "").strip()
    return {
        "argument_summary": summary
        or f"Potential redundancy or translational limits for {drug_a} + {drug_b}.",
        "claims": normalize_claims_list(res.get("claims"), drug_b, drug_a),
    }


# =============================================================================
# STEP 3B: AGENT 3 (DETERMINISTIC PRIMEKG CLAIM VERIFIER)
# =============================================================================
def resolve_claim_entity(
    text: str, pair: dict[str, Any], kg: dict[str, Any]
) -> tuple[str, str, str]:
    """Resolve a claim subject/object against PrimeKG drug and protein registries."""
    raw = str(text).strip()
    low = raw.lower()

    for d_name, did, kname in (
        (pair["drug_a"], pair["id_a"], pair["kg_name_a"]),
        (pair["drug_b"], pair["id_b"], pair["kg_name_b"]),
    ):
        d_no_par = re.sub(r"\([^)]*\)", " ", d_name.lower()).strip()
        if low == d_name.lower() or low == kname.lower() or (d_no_par and low == d_no_par):
            return "drug", did, kname

    did, kname, _ = map_drug_to_primekg(raw, kg["kg_drug_exact"], kg["kg_drug_lower"])
    if did is not None and kname is not None:
        return "drug", did, kname

    prot_map: dict[str, str] = kg["protein_upper_map"]
    candidates = [raw.upper()]
    for par in re.findall(r"\(([^)]+)\)", raw):
        candidates.append(par.strip().upper())
    no_par = re.sub(r"\([^)]*\)", " ", raw).strip().upper()
    candidates.append(no_par)
    for tok in re.split(r"[\s,/]+", no_par):
        if len(tok) >= 2:
            candidates.append(tok)

    for cand in candidates:
        if cand in prot_map:
            canonical = prot_map[cand]
            return "protein", canonical, canonical

    return "unknown", raw, raw


def verify_single_claim(
    claim_id: str,
    triple: dict[str, str],
    pair: dict[str, Any],
    kg: dict[str, Any],
    disease_genes_upper: set[str],
    disease_name: str,
) -> dict[str, str]:
    """Deterministically tag a claim against PrimeKG drug_protein + protein_protein ONLY."""
    subj = triple["subject"]
    rel = triple["relation"]
    obj = triple["object"]
    rel_norm = re.sub(r"[\s\-]+", "_", rel.strip().lower())

    e_subj = resolve_claim_entity(subj, pair, kg)
    e_obj = resolve_claim_entity(obj, pair, kg)

    drug_to_proteins: dict[str, dict[str, set[str]]] = kg["drug_to_proteins"]
    ppi_graph: nx.Graph = kg["ppi_graph"]
    is_negated = rel_norm.startswith(NEGATION_PREFIXES)

    if e_subj[0] == "drug" and e_obj[0] == "drug":
        return {
            "claim_id": claim_id,
            "subject": subj,
            "relation": rel,
            "object": obj,
            "kg_status": "Unverifiable",
            "kg_evidence": (
                f"Drug-drug claim ({e_subj[2]}, {rel}, {e_obj[2]}) excluded from PrimeKG "
                f"verification because all DrugBank drug_drug edges are mislabeled as "
                f"'synergistic interaction' (checked only in separate safety flag)."
            ),
        }

    if {e_subj[0], e_obj[0]} == {"drug", "protein"}:
        drug_ent = e_subj if e_subj[0] == "drug" else e_obj
        prot_ent = e_obj if e_obj[0] == "protein" else e_subj
        did, dname = drug_ent[1], drug_ent[2]
        pname = prot_ent[1]
        disp_rels = drug_to_proteins.get(did, {}).get(pname)

        if disp_rels:
            rel_str = ", ".join(sorted(disp_rels))
            if is_negated:
                return {
                    "claim_id": claim_id,
                    "subject": subj,
                    "relation": rel,
                    "object": obj,
                    "kg_status": "Contradicted",
                    "kg_evidence": (
                        f"PrimeKG contradiction: claim asserts '{rel}' between {dname} ({did}) "
                        f"and {pname}, but PrimeKG contains drug_protein ({rel_str}) edge."
                    ),
                }
            return {
                "claim_id": claim_id,
                "subject": subj,
                "relation": rel,
                "object": obj,
                "kg_status": "Supported",
                "kg_evidence": (
                    f"PrimeKG edge: {dname} ({did}) -> drug_protein ({rel_str}) -> {pname}."
                ),
            }
        return {
            "claim_id": claim_id,
            "subject": subj,
            "relation": rel,
            "object": obj,
            "kg_status": "Unverifiable",
            "kg_evidence": (
                f"No PrimeKG drug_protein edge between {dname} ({did}) and {pname}."
            ),
        }

    if e_subj[0] == "protein" and e_obj[0] == "protein":
        p1, p2 = e_subj[1], e_obj[1]
        if p1 == p2:
            return {
                "claim_id": claim_id,
                "subject": subj,
                "relation": rel,
                "object": obj,
                "kg_status": "Unverifiable",
                "kg_evidence": f"Self-relation on {p1} has no PrimeKG protein_protein edge.",
            }
        if ppi_graph.has_edge(p1, p2):
            dis_hits = [p for p in (p1, p2) if p.upper() in disease_genes_upper]
            dis_note = (
                f" ({disease_name} module gene: {', '.join(dis_hits)})"
                if dis_hits
                else ""
            )
            if is_negated:
                return {
                    "claim_id": claim_id,
                    "subject": subj,
                    "relation": rel,
                    "object": obj,
                    "kg_status": "Contradicted",
                    "kg_evidence": (
                        f"PrimeKG contradiction: claim asserts '{rel}' between {p1} and {p2}, "
                        f"but PrimeKG contains protein_protein (ppi) edge{dis_note}."
                    ),
                }
            return {
                "claim_id": claim_id,
                "subject": subj,
                "relation": rel,
                "object": obj,
                "kg_status": "Supported",
                "kg_evidence": (
                    f"PrimeKG PPI edge: {p1} -> protein_protein -> {p2}{dis_note}."
                ),
            }
        return {
            "claim_id": claim_id,
            "subject": subj,
            "relation": rel,
            "object": obj,
            "kg_status": "Unverifiable",
            "kg_evidence": f"No direct PrimeKG protein_protein edge between {p1} and {p2}.",
        }

    return {
        "claim_id": claim_id,
        "subject": subj,
        "relation": rel,
        "object": obj,
        "kg_status": "Unverifiable",
        "kg_evidence": (
            f"Entity unresolved in PrimeKG drug/protein schema: "
            f"subject='{subj}' ({e_subj[0]}), object='{obj}' ({e_obj[0]})."
        ),
    }


def run_judge_llm_only(
    groq: GroqRunner,
    model: str,
    pair: dict[str, Any],
    advocate: dict[str, Any],
    skeptic: dict[str, Any],
    disease_name: str,
    n_passes: int = JUDGE_PASSES,
    temperature: float = JUDGE_TEMPERATURE,
    preferred_slot: int | None = None,
) -> dict[str, Any]:
    """Agent 4 (a): 3-pass Judge (temp=0.3) using Advocate + Skeptic debate ONLY."""
    adv_t = "; ".join(
        f"({c['subject']},{c['relation']},{c['object']})" for c in advocate["claims"]
    )
    skp_t = "; ".join(
        f"({c['subject']},{c['relation']},{c['object']})" for c in skeptic["claims"]
    )
    sys_prompt = JUDGE_RULES.format(disease=disease_name) + " Use the debate ONLY."
    user_prompt = (
        f"Pair: {pair['drug_a']} + {pair['drug_b']}\n"
        f"Advocate: {_short_text(advocate['argument_summary'], 150)} | Claims: {adv_t}\n"
        f"Skeptic: {_short_text(skeptic['argument_summary'], 150)} | Claims: {skp_t}\n"
        f'JSON: {{"p_positive":0.01-0.99,"rationale":"<=2 sentences"}}'
    )
    default_rat = f"Debate-based verdict for {pair['drug_a']} + {pair['drug_b']}."
    pass_verdicts: list[dict[str, Any]] = []
    for p_idx in range(1, n_passes + 1):
        res = groq.generate_json(
            model,
            sys_prompt,
            user_prompt,
            meta={
                "pair_id": pair["pair_id"],
                "role": "judge_llm_only",
                "disease": disease_name,
                "pass": p_idx,
            },
            max_tokens=480,
            temperature=temperature,
            pass_idx=p_idx,
            preferred_slot=preferred_slot,
        )
        pass_verdicts.append(normalize_verdict(res, default_rat))
    return aggregate_judge_passes(pass_verdicts, default_rat)


def run_judge_llm_kg_verified(
    groq: GroqRunner,
    model: str,
    pair: dict[str, Any],
    advocate_summary: str,
    skeptic_summary: str,
    adv_verified: list[dict[str, str]],
    skp_verified: list[dict[str, str]],
    net_info: dict[str, Any],
    disease_name: str,
    n_passes: int = JUDGE_PASSES,
    temperature: float = JUDGE_TEMPERATURE,
    preferred_slot: int | None = None,
) -> dict[str, Any]:
    """Agent 4 (b): 3-pass Judge (temp=0.3) with debate + merged KG/PubMed RAG tags + network math."""
    def _fmt(c: dict[str, str]) -> str:
        st = c.get("rag_status") or c.get("kg_status", "Unsupported")
        if st == "Unverifiable":
            st = "Unsupported"
        pm = f" PMID:{c['rag_pmid']}" if c.get("rag_pmid") else ""
        return f"[{st}{pm}] ({c['subject']},{c['relation']},{c['object']})"

    adv_t = "; ".join(_fmt(c) for c in adv_verified)
    skp_t = "; ".join(_fmt(c) for c in skp_verified)
    nm = net_info["network_metrics"]
    ddi_note = "FLAGGED(safety warning, NOT synergy)" if net_info["ddi_flag"]["has_primekg_ddi_edge"] else "None"

    sys_prompt = JUDGE_RULES.format(disease=disease_name) + (
        " Weigh PrimeKG + PubMed RAG tags with network proximity z (< -1.65 significant) and "
        "separation s_AB (>=0 complementary). Claim tag rules: treat [Supported] as positive "
        "mechanistic evidence; treat [Refuted] or [Contradicted] as strong negative evidence; "
        "treat [Unsupported] as NEUTRAL (missing literature evidence, NOT falsification). "
        "PrimeKG DDI is a safety flag, NOT synergy proof."
    )
    user_prompt = (
        f"Pair: {pair['drug_a']} + {pair['drug_b']}\n"
        f"Advocate ({_short_text(advocate_summary, 110)}): {adv_t}\n"
        f"Skeptic ({_short_text(skeptic_summary, 110)}): {skp_t}\n"
        f"KG: zA={nm['proximity_z_a']:.2f}, zB={nm['proximity_z_b']:.2f}, "
        f"sAB={nm['separation_sab']:.2f}, path={nm['shortest_path_length']}, DDI={ddi_note}\n"
        f'JSON: {{"p_positive":0.01-0.99,"rationale":"<=2 sentences citing evidence"}}'
    )
    default_rat = (
        f"KG+RAG verdict for {pair['drug_a']} + {pair['drug_b']} "
        f"(z_A={nm['proximity_z_a']:.2f}, z_B={nm['proximity_z_b']:.2f}, s_AB={nm['separation_sab']:.2f})."
    )
    pass_verdicts: list[dict[str, Any]] = []
    for p_idx in range(1, n_passes + 1):
        res = groq.generate_json(
            model,
            sys_prompt,
            user_prompt,
            meta={
                "pair_id": pair["pair_id"],
                "role": "judge_llm_kg_rag",
                "disease": disease_name,
                "pass": p_idx,
            },
            max_tokens=520,
            temperature=temperature,
            pass_idx=p_idx,
            preferred_slot=preferred_slot,
        )
        pass_verdicts.append(normalize_verdict(res, default_rat))
    return aggregate_judge_passes(pass_verdicts, default_rat)


# =============================================================================
# STEP 4: EVALUATION & 5-FOLD PAPER-GROUPED CV RANKER
# =============================================================================
def compute_binary_metrics(
    y_true: np.ndarray, y_pred: np.ndarray, y_score: np.ndarray
) -> dict[str, float]:
    """Compute Balanced Accuracy, MCC, AUROC, and AUPRC safely."""
    bal_acc = float(balanced_accuracy_score(y_true, y_pred))
    mcc = float(matthews_corrcoef(y_true, y_pred))
    if len(np.unique(y_true)) == 2:
        auroc = float(roc_auc_score(y_true, y_score))
        auprc = float(average_precision_score(y_true, y_score))
    else:
        auroc = 0.5
        auprc = float(np.mean(y_true))
    return {
        "balanced_acc": round(bal_acc, 4),
        "mcc": round(mcc, 4),
        "auroc": round(auroc, 4),
        "auprc": round(auprc, 4),
    }


def run_cv_logistic_arm(
    X: np.ndarray, y: np.ndarray, groups: np.ndarray, n_splits: int = 5
) -> tuple[np.ndarray, np.ndarray]:
    """Run paper/pair-grouped CV (StratifiedGroupKFold by PMID) with L2 LogisticRegression."""
    neg_groups = len(set(groups[y == 0]))
    pos_groups = len(set(groups[y == 1]))
    k = min(n_splits, max(2, min(neg_groups, pos_groups)))
    sgkf = StratifiedGroupKFold(n_splits=k, shuffle=True, random_state=SEED)

    oof_prob = np.zeros(len(y), dtype=float)
    oof_pred = np.zeros(len(y), dtype=int)

    for tr_idx, te_idx in sgkf.split(X, y, groups):
        if len(np.unique(y[tr_idx])) < 2:
            maj = int(round(np.mean(y[tr_idx])))
            oof_prob[te_idx] = float(maj)
            oof_pred[te_idx] = maj
            continue
        scaler = StandardScaler()
        X_tr = scaler.fit_transform(X[tr_idx])
        X_te = scaler.transform(X[te_idx])
        clf = LogisticRegression(
            penalty="l2",
            C=0.5,
            class_weight="balanced",
            random_state=SEED,
            max_iter=1000,
        )
        clf.fit(X_tr, y[tr_idx])
        oof_prob[te_idx] = clf.predict_proba(X_te)[:, 1]
        oof_pred[te_idx] = clf.predict(X_te)

    return oof_pred, oof_prob


def verdict_to_pos_prob(verdict: dict[str, Any]) -> tuple[int, float]:
    """Convert verdict dict into binary prediction + P(Positive) score."""
    if "p_positive" in verdict and verdict["p_positive"] is not None:
        p = float(verdict["p_positive"])
        return (1 if p >= 0.5 else 0), p
    conf = float(verdict["confidence"])
    if verdict["label"] == "Positive":
        return 1, conf
    return 0, 1.0 - conf


def evaluate_four_arms(
    pair_evaluations: list[dict[str, Any]],
    mapped_pairs: list[dict[str, Any]],
    kg: dict[str, Any],
    disease_genes_upper: set[str],
    llm_completed: bool = True,
) -> tuple[list[dict[str, Any]], list[float]]:
    """Evaluate 4 arms under 5-fold paper-grouped CV; return arms + per-pair rank scores."""
    y = np.array(
        [1 if p["ground_truth"] == "Positive" else 0 for p in pair_evaluations],
        dtype=int,
    )
    groups = np.array(
        [
            p["pmid"] if p["pmid"] else f"no_pmid_{p['pair_id']}"
            for p in pair_evaluations
        ]
    )

    # Arm 1: Naive direct gene-overlap baseline
    naive_pred = np.zeros(len(pair_evaluations), dtype=int)
    drug_to_proteins = kg["drug_to_proteins"]
    for i, pair in enumerate(mapped_pairs):
        ta_upper = {t.upper() for t in drug_to_proteins.get(pair["id_a"], {}).keys()}
        tb_upper = {t.upper() for t in drug_to_proteins.get(pair["id_b"], {}).keys()}
        ov_a = ta_upper & disease_genes_upper
        ov_b = tb_upper & disease_genes_upper
        naive_pred[i] = 1 if (ov_a and ov_b and ov_a.isdisjoint(ov_b)) else 0
    arm1_metrics = compute_binary_metrics(y, naive_pred, naive_pred.astype(float))

    # Arm 2: KG-Only (L2 Logistic Regression on z_A, z_B, s_AB)
    X_kg = np.array(
        [
            [
                p["network_metrics"]["proximity_z_a"],
                p["network_metrics"]["proximity_z_b"],
                p["network_metrics"]["separation_sab"],
            ]
            for p in pair_evaluations
        ],
        dtype=float,
    )
    kg_pred, kg_prob = run_cv_logistic_arm(X_kg, y, groups, n_splits=5)
    arm2_metrics = compute_binary_metrics(y, kg_pred, kg_prob)

    if not llm_completed:
        arms_pending = [
            {"arm": "Coated-LLM Naive Overlap", **arm1_metrics},
            {"arm": "KG-Only (z-scores)", **arm2_metrics},
            {
                "arm": "LLM-Only (No KG)",
                "balanced_acc": None,
                "mcc": None,
                "auroc": None,
                "auprc": None,
            },
            {
                "arm": "LLM + KG Verified",
                "balanced_acc": None,
                "mcc": None,
                "auroc": None,
                "auprc": None,
            },
        ]
        return arms_pending, [round(float(x), 4) for x in kg_prob]

    # Arm 3: LLM-Only (No KG)
    llm_only_preds = np.zeros(len(pair_evaluations), dtype=int)
    llm_only_probs = np.zeros(len(pair_evaluations), dtype=float)
    for i, p in enumerate(pair_evaluations):
        pred_i, prob_i = verdict_to_pos_prob(p["verdicts"]["llm_only"])
        llm_only_preds[i] = pred_i
        llm_only_probs[i] = prob_i
    arm3_metrics = compute_binary_metrics(y, llm_only_preds, llm_only_probs)

    # Arm 4: LLM + KG + PubMed RAG (Regularized Logistic Ranker)
    # Uses Supported ratio & Refuted/Contradicted ratio (treating Unsupported strictly neutral)
    X_fused = np.zeros((len(pair_evaluations), 6), dtype=float)
    for i, p in enumerate(pair_evaluations):
        claims = p["advocate_claims"] + p["skeptic_claims"]
        n_sup = sum(1 for c in claims if (c.get("rag_status") or c.get("kg_status")) == "Supported")
        n_ref = sum(1 for c in claims if (c.get("rag_status") or c.get("kg_status")) in {"Refuted", "Contradicted"})
        sup_ratio = float(n_sup) / max(1, len(claims))
        ref_ratio = float(n_ref) / max(1, len(claims))
        _, j_prob = verdict_to_pos_prob(p["verdicts"]["llm_kg_verified"])
        X_fused[i] = [
            p["network_metrics"]["proximity_z_a"],
            p["network_metrics"]["proximity_z_b"],
            p["network_metrics"]["separation_sab"],
            sup_ratio,
            ref_ratio,
            j_prob,
        ]

    fused_pred, fused_prob = run_cv_logistic_arm(X_fused, y, groups, n_splits=5)
    arm4_metrics = compute_binary_metrics(y, fused_pred, fused_prob)

    return (
        [
            {"arm": "Coated-LLM Naive Overlap", **arm1_metrics},
            {"arm": "KG-Only (z-scores)", **arm2_metrics},
            {"arm": "LLM-Only (No KG)", **arm3_metrics},
            {"arm": "LLM + KG + PubMed RAG", **arm4_metrics},
        ],
        [round(float(x), 4) for x in fused_prob],
    )


# =============================================================================
# STEP 5: SAMPLE 50 REAL TRIPLES, COMPACT KG INDEX & EXPORTS
# =============================================================================
def sample_human_claim_audit(
    pair_evaluations: list[dict[str, Any]],
    sample_size: int = HUMAN_AUDIT_SAMPLE_SIZE,
) -> list[dict[str, Any]]:
    """Stratified deterministic sample of 50 real triples with human_status='Pending'."""
    pool: list[dict[str, Any]] = []
    for p in pair_evaluations:
        for role, claims_key in (("Advocate", "advocate_claims"), ("Skeptic", "skeptic_claims")):
            for c in p[claims_key]:
                pool.append(
                    {
                        "claim_id": c["claim_id"],
                        "pair_id": p["pair_id"],
                        "agent_role": role,
                        "triple_text": f"({c['subject']}, {c['relation']}, {c['object']})",
                        "kg_status": c["kg_status"],
                        "human_status": "Pending",
                        "evidence_url": "",
                        "failure_category": "None",
                        "reviewer_name": "",
                    }
                )

    if len(pool) <= sample_size:
        return pool

    rng = random.Random(SEED)
    by_status: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in pool:
        by_status[row["kg_status"]].append(row)
    for lst in by_status.values():
        rng.shuffle(lst)

    sampled: list[dict[str, Any]] = []
    sampled.extend(by_status["Contradicted"][:15])
    remaining = sample_size - len(sampled)
    sup_pool = by_status["Supported"]
    unv_pool = by_status["Unverifiable"]
    sup_target = min(len(sup_pool), remaining // 2 + remaining % 2)
    unv_target = min(len(unv_pool), remaining - sup_target)
    if sup_target + unv_target < remaining:
        sup_target = min(len(sup_pool), remaining - unv_target)

    sampled.extend(sup_pool[:sup_target])
    sampled.extend(unv_pool[:unv_target])

    used_ids = {r["claim_id"] for r in sampled}
    if len(sampled) < sample_size:
        leftover = [r for r in pool if r["claim_id"] not in used_ids]
        rng.shuffle(leftover)
        sampled.extend(leftover[: sample_size - len(sampled)])

    sampled.sort(
        key=lambda r: int(m.group(1)) if (m := re.search(r"(\d+)", r["claim_id"])) else 0
    )
    return sampled[:sample_size]


def build_compact_kg_index(
    kg: dict[str, Any],
    disease_genes_dict: dict[str, set[str]],
    all_cohort_pairs: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Build a compact PrimeKG browser index for GitHub Pages Live Groq Mode:
      - All drugs with drug_protein edges (name -> DB_ID & DB_ID -> targets)
      - Disease gene modules for Alzheimer's, Parkinson's, and Type 2 Diabetes
      - PPI edges connecting disease module genes and cohort drug targets
      - DDI pairs touching cohort drugs or top drugs
    """
    d2p = kg["drug_to_proteins"]
    drug_names: dict[str, list[str]] = {}
    for lower_name, (did, canonical_name) in kg["kg_drug_lower"].items():
        if did in d2p:
            drug_names[lower_name] = [did, canonical_name]

    # Also register synonym aliases
    for alias, target_lower in SYNONYM_MAP.items():
        if target_lower in kg["kg_drug_lower"]:
            did, cname = kg["kg_drug_lower"][target_lower]
            drug_names[alias] = [did, cname]

    drug_targets: dict[str, dict[str, list[str]]] = {}
    for did, prot_map in d2p.items():
        drug_targets[did] = {p: sorted(rels) for p, rels in prot_map.items()}

    # Include PPI neighbors for disease genes + cohort drug targets (kept compact for static JSON)
    cohort_drug_ids = {p["id_a"] for p in all_cohort_pairs} | {p["id_b"] for p in all_cohort_pairs}
    focus_proteins: set[str] = set()
    for genes in disease_genes_dict.values():
        for g in genes:
            if g in kg["protein_upper_map"]:
                focus_proteins.add(kg["protein_upper_map"][g])
    for did in cohort_drug_ids:
        focus_proteins |= set(d2p.get(did, {}).keys())

    ppi_graph: nx.Graph = kg["ppi_graph"]
    ppi_edges_compact: list[list[str]] = []
    for u, v in ppi_graph.edges():
        if u in focus_proteins and v in focus_proteins:
            ppi_edges_compact.append([u, v] if u <= v else [v, u])

    ddi_scope_ids = cohort_drug_ids | {
        did
        for did, _ in sorted(
            d2p.items(), key=lambda kv: (-len(kv[1]), kv[0])
        )[:400]
    }
    ddi_compact: dict[str, str] = {}
    for (a, b), disp in kg["ddi_lookup"].items():
        if a in ddi_scope_ids and b in ddi_scope_ids:
            ddi_compact[f"{a}|{b}"] = disp

    return {
        "drug_names": drug_names,
        "drug_targets": drug_targets,
        "disease_genes": {k: sorted(v) for k, v in disease_genes_dict.items()},
        "ppi_edges": sorted(set(map(tuple, ppi_edges_compact))),
        "ddi_pairs": ddi_compact,
    }


def write_json(path: Path, payload: Any, compact: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = (
        json.dumps(payload, separators=(",", ":"))
        if compact
        else json.dumps(payload, indent=2) + "\n"
    )
    path.write_text(text, encoding="utf-8")
    print(f"Exported: {path}")


# =============================================================================
# COHORT RUNNER
# =============================================================================
def _norm_tkey(subj: str, rel: str, obj: str) -> str:
    return "|||".join(re.sub(r"\s+", " ", str(x).strip().lower()) for x in (subj, rel, obj))


def _apply_rag_resolution(
    claim: dict[str, str],
    rag_resolutions: dict[str, dict[str, Any]],
) -> dict[str, str]:
    out = dict(claim)
    kg_st = out.get("kg_status", "Unverifiable")
    if kg_st in ("Supported", "Contradicted"):
        out["rag_status"] = kg_st
        out.setdefault("rag_pmid", "")
        out.setdefault("rag_source", "PrimeKG")
        out.setdefault("rag_evidence", out.get("kg_evidence", ""))
        return out

    tk = _norm_tkey(out["subject"], out["relation"], out["object"])
    rec = rag_resolutions.get(tk)
    if rec:
        out["rag_status"] = rec.get("rag_status", "Unsupported")
        out["rag_pmid"] = rec.get("rag_pmid", "")
        out["rag_source"] = rec.get("rag_source", "Blind PubMed+Groq RAG")
        out["rag_evidence"] = rec.get("rag_evidence", "")
    else:
        out["rag_status"] = "Unsupported"
        out["rag_pmid"] = ""
        out["rag_source"] = "Unresolved"
        out["rag_evidence"] = out.get("kg_evidence", "")
    return out


def evaluate_disease_cohort(
    disease_key: str,
    disease_name: str,
    mapped_pairs: list[dict[str, Any]],
    disease_genes_upper: set[str],
    kg: dict[str, Any],
    ppi_context: dict[str, Any],
    n_null_samples: int,
    groq: GroqRunner | None,
    advocate_model: str,
    judge_model: str,
    run_probe: bool,
    dry_graph_only: bool,
    kg_precompute_only: bool,
    stage: str = "all",
    seeded_pairs_by_id: dict[str, dict[str, Any]] | None = None,
    rag_resolutions: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run graph math, optional Groq Advocate/Skeptic + PrimeKG verifier, RAG merge, and 3-pass Judge v1.1."""
    print(f"\n=== EVALUATING COHORT: {disease_name} ({len(mapped_pairs)} pairs, stage={stage}) ===")
    pair_net_metrics, raw_path_summary, genes_in_lcc = compute_all_network_metrics(
        mapped_pairs, kg, disease_genes_upper, n_null_samples, ppi_context
    )

    llm_active = groq is not None
    pair_evaluations: list[dict[str, Any]] = []
    claim_counter = 1
    seeded_pairs_by_id = seeded_pairs_by_id or {}
    rag_resolutions = rag_resolutions or {}

    # Advance claim_counter cleanly past any seeded claims
    for sp in seeded_pairs_by_id.values():
        for cl in sp.get("advocate_claims", []) + sp.get("skeptic_claims", []):
            m = re.search(r"(\d+)", str(cl.get("claim_id", "")))
            if m:
                claim_counter = max(claim_counter, int(m.group(1)) + 1)

    can_parallel_judge = (
        llm_active
        and groq is not None
        and stage == "judge"
        and len(groq.api_keys) > 1
        and all(
            (p["pair_id"] in seeded_pairs_by_id)
            and seeded_pairs_by_id[p["pair_id"]].get("advocate_claims")
            and seeded_pairs_by_id[p["pair_id"]].get("skeptic_claims")
            for p in mapped_pairs
        )
    )

    if can_parallel_judge:
        assert groq is not None
        n_workers = min(len(groq.api_keys), len(mapped_pairs))
        print(f"Running parallel 3-pass Judge v1.1 across {n_workers} Groq API keys ({len(mapped_pairs)} pairs)...")
        ordered_results: list[dict[str, Any] | None] = [None] * len(mapped_pairs)
        print_lock = threading.Lock()

        def _worker_judge(pos_idx: int, pair_item: dict[str, Any]) -> tuple[int, dict[str, Any]]:
            pid_w = pair_item["pair_id"]
            net_w = pair_net_metrics[pid_w]
            seeded_w = seeded_pairs_by_id[pid_w]
            slot = pos_idx % len(groq.api_keys)
            t_w = time.time()
            probe_w = {"recalled": bool(seeded_w.get("memorization_recalled", False))}
            adv_v = [dict(c) for c in seeded_w["advocate_claims"]]
            skp_v = [dict(c) for c in seeded_w["skeptic_claims"]]
            if rag_resolutions:
                adv_v = [_apply_rag_resolution(c, rag_resolutions) for c in adv_v]
                skp_v = [_apply_rag_resolution(c, rag_resolutions) for c in skp_v]
            adv_r = {
                "argument_summary": f"Advocate mechanistic arguments for {pair_item['drug_a']} + {pair_item['drug_b']}.",
                "claims": adv_v,
            }
            skp_r = {
                "argument_summary": f"Skeptic mechanistic critiques for {pair_item['drug_a']} + {pair_item['drug_b']}.",
                "claims": skp_v,
            }
            v_only = run_judge_llm_only(
                groq, judge_model, pair_item, adv_r, skp_r, disease_name, preferred_slot=slot
            )
            v_kg = run_judge_llm_kg_verified(
                groq,
                judge_model,
                pair_item,
                adv_r["argument_summary"],
                skp_r["argument_summary"],
                adv_v,
                skp_v,
                net_w,
                disease_name,
                preferred_slot=slot,
            )
            with print_lock:
                print(
                    f"  [key#{slot + 1} | {pos_idx + 1:02d}/{len(mapped_pairs)}] {pid_w} "
                    f"({pair_item['drug_a']} + {pair_item['drug_b']}) | GT={pair_item['ground_truth']} "
                    f"| LLM_p={v_only['p_positive']:.2f} | KG+RAG_p={v_kg['p_positive']:.2f} | {time.time() - t_w:.1f}s"
                )
            rec_out = {
                "pair_id": pid_w,
                "drug_a": pair_item["drug_a"],
                "drug_b": pair_item["drug_b"],
                "ground_truth": pair_item["ground_truth"],
                "pmid": pair_item["pmid"],
                "pair_source": pair_item.get("pair_source", ""),
                "benchmark_tier": pair_item.get("benchmark_tier", "Tier 1"),
                "memorization_recalled": bool(probe_w["recalled"]),
                "ddi_flag": net_w["ddi_flag"],
                "network_metrics": net_w["network_metrics"],
                "pair_proximity_z": net_w["pair_proximity_z"],
                "subgraph": net_w["subgraph"],
                "advocate_claims": adv_v,
                "skeptic_claims": skp_v,
                "verdicts": {
                    "llm_only": v_only,
                    "llm_kg_verified": v_kg,
                },
            }
            return pos_idx, rec_out

        with ThreadPoolExecutor(max_workers=n_workers) as pool:
            futs = [pool.submit(_worker_judge, i, pr) for i, pr in enumerate(mapped_pairs)]
            for fut in as_completed(futs):
                pos_i, rec_i = fut.result()
                ordered_results[pos_i] = rec_i
        pair_evaluations = [r for r in ordered_results if r is not None]
    else:
        for idx, pair in enumerate(mapped_pairs, start=1):
            pid = pair["pair_id"]
            net_info = pair_net_metrics[pid]
            seeded = seeded_pairs_by_id.get(pid)

            if llm_active:
                assert groq is not None
                t_p = time.time()

                if seeded is not None and seeded.get("advocate_claims") and seeded.get("skeptic_claims"):
                    # Reuse cached/seeded Advocate + Skeptic claims (preserves exact Tier-1 claim IDs!)
                    probe_res = {"recalled": bool(seeded.get("memorization_recalled", False))}
                    adv_verified = [dict(c) for c in seeded["advocate_claims"]]
                    skp_verified = [dict(c) for c in seeded["skeptic_claims"]]
                    adv_raw = {
                        "argument_summary": f"Advocate mechanistic arguments for {pair['drug_a']} + {pair['drug_b']}.",
                        "claims": adv_verified,
                    }
                    skp_raw = {
                        "argument_summary": f"Skeptic mechanistic critiques for {pair['drug_a']} + {pair['drug_b']}.",
                        "claims": skp_verified,
                    }
                else:
                    probe_res = (
                        run_memorization_probe(
                            groq, advocate_model, pair["drug_a"], pair["drug_b"], disease_name, pid
                        )
                        if run_probe
                        else {"recalled": False}
                    )
                    adv_raw = run_advocate_agent(
                        groq, advocate_model, pair["drug_a"], pair["drug_b"], disease_name, pid
                    )
                    skp_raw = run_skeptic_agent(
                        groq, advocate_model, pair["drug_a"], pair["drug_b"], disease_name, pid
                    )
                    adv_verified = [
                        verify_single_claim(
                            f"C{claim_counter + j}",
                            c,
                            pair,
                            kg,
                            disease_genes_upper,
                            disease_name,
                        )
                        for j, c in enumerate(adv_raw["claims"])
                    ]
                    claim_counter += len(adv_verified)
                    skp_verified = [
                        verify_single_claim(
                            f"C{claim_counter + j}",
                            c,
                            pair,
                            kg,
                            disease_genes_upper,
                            disease_name,
                        )
                        for j, c in enumerate(skp_raw["claims"])
                    ]
                    claim_counter += len(skp_verified)

                if rag_resolutions:
                    adv_verified = [_apply_rag_resolution(c, rag_resolutions) for c in adv_verified]
                    skp_verified = [_apply_rag_resolution(c, rag_resolutions) for c in skp_verified]

                if stage == "prepare":
                    verdict_llm_only = (seeded.get("verdicts") or {}).get("llm_only") if seeded else None
                    verdict_llm_kg = (seeded.get("verdicts") or {}).get("llm_kg_verified") if seeded else None
                    print(
                        f"  [PREP {idx:02d}/{len(mapped_pairs)}] {pid} ({pair['drug_a']} + {pair['drug_b']}) "
                        f"| GT={pair['ground_truth']} | claims={len(adv_verified)+len(skp_verified)}"
                    )
                else:
                    verdict_llm_only = run_judge_llm_only(
                        groq, judge_model, pair, adv_raw, skp_raw, disease_name
                    )
                    verdict_llm_kg = run_judge_llm_kg_verified(
                        groq,
                        judge_model,
                        pair,
                        adv_raw["argument_summary"],
                        skp_raw["argument_summary"],
                        adv_verified,
                        skp_verified,
                        net_info,
                        disease_name,
                    )
                    print(
                        f"  [{idx:02d}/{len(mapped_pairs)}] {pid} ({pair['drug_a']} + {pair['drug_b']}) "
                        f"| GT={pair['ground_truth']} "
                        f"| LLM_p={verdict_llm_only['p_positive']:.2f} "
                        f"| KG+RAG_p={verdict_llm_kg['p_positive']:.2f} | {time.time() - t_p:.1f}s"
                    )
            elif dry_graph_only:
                ta_list = sorted(kg["drug_to_proteins"].get(pair["id_a"], {}).keys())
                tb_list = sorted(kg["drug_to_proteins"].get(pair["id_b"], {}).keys())
                probe_res = {"recalled": False}
                adv_raw = {
                    "argument_summary": "Graph-only dry run.",
                    "claims": [
                        {"subject": pair["drug_a"], "relation": "targets", "object": ta_list[0] if ta_list else "UNKNOWN_A"},
                        {"subject": pair["drug_b"], "relation": "targets", "object": tb_list[0] if tb_list else "UNKNOWN_B"},
                    ],
                }
                skp_raw = {
                    "argument_summary": "Graph-only dry run skeptic.",
                    "claims": [
                        {"subject": pair["drug_a"], "relation": "does_not_target", "object": ta_list[0] if ta_list else "UNKNOWN_A"},
                        {"subject": pair["drug_a"], "relation": "interacts_with", "object": pair["drug_b"]},
                    ],
                }
                adv_verified = [
                    verify_single_claim(f"C{claim_counter + j}", c, pair, kg, disease_genes_upper, disease_name)
                    for j, c in enumerate(adv_raw["claims"])
                ]
                claim_counter += len(adv_verified)
                skp_verified = [
                    verify_single_claim(f"C{claim_counter + j}", c, pair, kg, disease_genes_upper, disease_name)
                    for j, c in enumerate(skp_raw["claims"])
                ]
                claim_counter += len(skp_verified)
                verdict_llm_only = {"label": "Positive", "confidence": 0.65, "rationale": "Dry-run placeholder."}
                verdict_llm_kg = {
                    "label": "Positive" if net_info["pair_proximity_z"] < SIGNIFICANCE_THRESHOLD_Z else "Negative",
                    "confidence": 0.70,
                    "rationale": "Dry-run KG placeholder.",
                }
            else:
                # --kg-precompute-only: keep LLM fields cleanly empty (no fabricated verdicts)
                probe_res = {"recalled": False}
                adv_verified = []
                skp_verified = []
                verdict_llm_only = None
                verdict_llm_kg = None

            pair_evaluations.append(
                {
                    "pair_id": pid,
                    "drug_a": pair["drug_a"],
                    "drug_b": pair["drug_b"],
                    "ground_truth": pair["ground_truth"],
                    "pmid": pair["pmid"],
                    "pair_source": pair.get("pair_source", ""),
                    "benchmark_tier": pair.get("benchmark_tier", "Tier 1"),
                    "memorization_recalled": bool(probe_res["recalled"]),
                    "ddi_flag": net_info["ddi_flag"],
                    "network_metrics": net_info["network_metrics"],
                    "pair_proximity_z": net_info["pair_proximity_z"],
                    "subgraph": net_info["subgraph"],
                    "advocate_claims": adv_verified,
                    "skeptic_claims": skp_verified,
                    "verdicts": (
                        {
                            "llm_only": verdict_llm_only,
                            "llm_kg_verified": verdict_llm_kg,
                        }
                        if verdict_llm_only is not None
                        else None
                    ),
                }
            )

    eval_ready = (llm_active and stage != "prepare") or dry_graph_only
    arms, ranker_scores = evaluate_four_arms(
        pair_evaluations,
        mapped_pairs,
        kg,
        disease_genes_upper,
        llm_completed=eval_ready,
    )

    for p, score in zip(pair_evaluations, ranker_scores):
        p["ranker_score"] = score

    print(f"5-Fold CV Metrics ({disease_name}): {arms}")

    return {
        "disease_key": disease_key,
        "disease_name": disease_name,
        "gene_count": len(disease_genes_upper),
        "gene_count_lcc": genes_in_lcc,
        "pair_evaluations": pair_evaluations,
        "pair_net_metrics": pair_net_metrics,
        "raw_path_summary": raw_path_summary,
        "arms": arms,
        "llm_completed": llm_active,
    }


# =============================================================================
# MAIN PIPELINE ORCHESTRATOR
# =============================================================================
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run disease-agnostic 4-agent + PrimeKG ranker via free Groq API."
    )
    parser.add_argument("--audit-path", default=AUDIT_DATASET_PATH)
    parser.add_argument("--kg-path", default=PRIMEKG_PATH)
    parser.add_argument("--disease-genes-path", default=DISEASE_GENES_PATH)
    parser.add_argument("--disease-name", default=DISEASE_NAME)
    parser.add_argument("--output-dir", default=OUTPUT_DIR)
    parser.add_argument("--results-json", default=RESULTS_JSON_PATH)
    parser.add_argument("--cache-dir", default=CACHE_DIR)
    parser.add_argument("--advocate-model", default=ADVOCATE_SKEPTIC_MODEL)
    parser.add_argument("--judge-model", default=JUDGE_MODEL)
    parser.add_argument("--sleep-seconds", type=float, default=MIN_CALL_INTERVAL_SEC)
    parser.add_argument("--n-null-samples", type=int, default=N_NULL_SAMPLES)
    parser.add_argument("--skip-probe", action="store_true")
    parser.add_argument(
        "--diseases",
        choices=["all", "alzheimers"],
        default="all",
        help="Run Alzheimer's + Parkinson's + T2D ('all') or Alzheimer's only.",
    )
    parser.add_argument(
        "--kg-precompute-only",
        action="store_true",
        help="Export real PrimeKG metrics & compact kg_index to --results-json without calling Groq.",
    )
    parser.add_argument(
        "--test-graph-only",
        action="store_true",
        help="Dry-test full schema export & CV code paths locally without calling Groq.",
    )
    parser.add_argument("--tiers-json", default="", help="Optional benchmark_tiers.json to load balanced Tier 2 pairs (n=86).")
    parser.add_argument("--seed-claims-json", default="", help="Optional existing pair_evaluations.json to seed exact Tier 1 claims.")
    parser.add_argument("--rag-resolutions", default="", help="Optional rag_claim_resolutions.json from pubmed_groq_verify.py.")
    parser.add_argument("--prepared-out", default="data/prepared_pairs_pre_rag.json", help="Output path when --stage=prepare.")
    parser.add_argument("--stage", choices=["all", "prepare", "judge"], default="all")
    parser.add_argument("--skip-results-json", action="store_true", help="Do not overwrite multi-disease results.json.")
    parser.add_argument("--preserve-human-audit", action="store_true", help="Keep audited human_claim_audit.json intact.")
    return parser.parse_args()


def main() -> None:
    set_global_seed(SEED)
    args = parse_args()

    n_null = max(200, min(1000, int(args.n_null_samples)))
    audit_path = resolve_input_path(
        args.audit_path,
        [
            "ad-combo-explorer/public/data/audit_dataset.json",
            "public/data/audit_dataset.json",
            "/content/audit_dataset.json",
        ],
        "audit_dataset.json",
    )
    kg_path = resolve_input_path(
        args.kg_path,
        ["data/primekg/kg.csv", "/content/kg.csv"],
        "PrimeKG kg.csv",
    )
    disease_genes_path = resolve_input_path(
        args.disease_genes_path,
        [
            "data/coated_llm/Agora-gene-list.csv",
            "Coated-LLM/Data/Agora-gene-list.csv",
            "/content/Agora-gene-list.csv",
        ],
        "DISEASE_GENES_PATH",
    )

    out_dir = resolve_output_dir(args.output_dir)
    results_json_path = Path(args.results_json).resolve()
    cache_dir = Path(args.cache_dir).resolve()
    cache_dir.mkdir(parents=True, exist_ok=True)
    groq_cache_path = cache_dir / "groq_cache.json"

    groq: GroqRunner | None = None
    if not args.kg_precompute_only and not args.test_graph_only:
        api_key = (
            os.environ.get("GROQ_API_KEYS", "").strip()
            or os.environ.get("GROQ_API_KEY", "").strip()
        )
        groq = GroqRunner(
            api_key=api_key,
            cache_path=groq_cache_path,
            min_interval_sec=args.sleep_seconds,
        )

    print("=== CONFIG ===")
    print(f"Primary Disease : {args.disease_name}")
    print(f"Audit JSON      : {audit_path}")
    print(f"PrimeKG CSV     : {kg_path}")
    print(f"Disease Genes   : {disease_genes_path}")
    print(f"Output Dir      : {out_dir}")
    print(f"Results JSON    : {results_json_path}")
    print(f"Groq Cache      : {groq_cache_path}")
    print(f"Models          : Advocate/Skeptic={args.advocate_model}, Judge={args.judge_model}")

    # Load PrimeKG & shared PPI LCC context once
    kg = load_primekg_and_ddi_lookup(kg_path, cache_dir)
    ppi_graph: nx.Graph = kg["ppi_graph"]
    lcc_nodes = max(nx.connected_components(ppi_graph), key=len)
    ppi_lcc = ppi_graph.subgraph(lcc_nodes).copy()
    bins, node_to_bin = build_degree_bins(ppi_lcc, min_bin_size=100)
    node_list = list(ppi_lcc.nodes())
    node_to_idx = {n: i for i, n in enumerate(node_list)}
    adj_csr = nx.to_scipy_sparse_array(
        ppi_lcc, nodelist=node_list, format="csr", dtype=np.float32
    )
    ppi_context = {
        "ppi_lcc": ppi_lcc,
        "lcc_nodes": lcc_nodes,
        "bins": bins,
        "node_to_bin": node_to_bin,
        "node_list": node_list,
        "node_to_idx": node_to_idx,
        "adj_csr": adj_csr,
    }

    # 1. Primary Disease Cohort (Alzheimer's disease — either audit_dataset Tier 1 or full Tier 2 balanced benchmark)
    clean_rows, raw_rows_count, corrupted_removed = load_audit_pairs(audit_path)
    ad_genes_upper = load_disease_genes(disease_genes_path)
    if args.tiers_json and Path(args.tiers_json).exists():
        tiers_obj = json.loads(Path(args.tiers_json).read_text(encoding="utf-8"))
        ad_pairs = tiers_obj["tier_2_pairs"]
        print(f"Loaded Tier 2 Balanced Benchmark from {args.tiers_json}: {len(ad_pairs)} pairs")
    else:
        ad_pairs = map_clean_pairs(clean_rows, kg)

    seeded_by_id: dict[str, dict[str, Any]] = {}
    if args.seed_claims_json and Path(args.seed_claims_json).exists():
        seeded_raw = json.loads(Path(args.seed_claims_json).read_text(encoding="utf-8"))
        seeded_by_pair: dict[tuple[str, str], dict[str, Any]] = {
            tuple(sorted((str(sp["drug_a"]).strip().lower(), str(sp["drug_b"]).strip().lower()))): sp
            for sp in seeded_raw
        }
        for p in ad_pairs:
            pk = tuple(sorted((str(p["drug_a"]).strip().lower(), str(p["drug_b"]).strip().lower())))
            if pk in seeded_by_pair:
                seeded_by_id[p["pair_id"]] = seeded_by_pair[pk]
        print(
            f"Loaded {len(seeded_raw)} seeded pairs -> matched {len(seeded_by_id)}/{len(ad_pairs)} current cohort pairs by drug names"
        )

    rag_resolutions: dict[str, dict[str, Any]] = {}
    if args.rag_resolutions and Path(args.rag_resolutions).exists():
        rag_resolutions = json.loads(Path(args.rag_resolutions).read_text(encoding="utf-8"))
        print(f"Loaded {len(rag_resolutions)} PubMed/Human RAG claim resolutions from {args.rag_resolutions}")

    ad_res = evaluate_disease_cohort(
        disease_key="alzheimers",
        disease_name=args.disease_name,
        mapped_pairs=ad_pairs,
        disease_genes_upper=ad_genes_upper,
        kg=kg,
        ppi_context=ppi_context,
        n_null_samples=n_null,
        groq=groq,
        advocate_model=args.advocate_model,
        judge_model=args.judge_model,
        run_probe=(not args.skip_probe),
        dry_graph_only=args.test_graph_only,
        kg_precompute_only=args.kg_precompute_only,
        stage=args.stage,
        seeded_pairs_by_id=seeded_by_id,
        rag_resolutions=rag_resolutions,
    )

    if args.stage == "prepare":
        prep_out = Path(args.prepared_out)
        write_json(prep_out, ad_res["pair_evaluations"])
        print(f"\nStage 'prepare' complete! Next run pubmed_groq_verify.py on {prep_out}")
        return

    disease_bundles: dict[str, Any] = {}
    disease_genes_dict: dict[str, set[str]] = {"alzheimers": ad_genes_upper}
    all_cohort_pairs: list[dict[str, Any]] = list(ad_pairs)

    def _to_results_bundle(res: dict[str, Any], gene_src: str, pair_src: str) -> dict[str, Any]:
        pairs_ranked = sorted(
            res["pair_evaluations"],
            key=lambda p: (-float(p["ranker_score"]), p["pair_id"]),
        )
        return {
            "id": res["disease_key"],
            "name": res["disease_name"],
            "gene_source": gene_src,
            "pair_source": pair_src,
            "gene_count": res["gene_count"],
            "gene_count_lcc": res["gene_count_lcc"],
            "pair_count": len(pairs_ranked),
            "ddi_flagged_count": sum(
                1 for p in pairs_ranked if p["ddi_flag"]["has_primekg_ddi_edge"]
            ),
            "llm_completed": res["llm_completed"],
            "arms": res["arms"],
            "pairs": pairs_ranked,
        }

    disease_bundles["alzheimers"] = _to_results_bundle(
        ad_res,
        f"{disease_genes_path.name} ({ad_res['gene_count']} genes, {ad_res['gene_count_lcc']} in PPI LCC)",
        f"Audited Coated-LLM ({len(ad_pairs)} clean PrimeKG-mapped pairs)",
    )

    # 2. Additional PrimeKG Disease Cohorts (Parkinson's & Type 2 Diabetes)
    if args.diseases == "all":
        for d_key, cfg in PRIMEKG_EXTRA_DISEASES.items():
            d_primekg_name = cfg["primekg_disease_name"]
            d_genes = kg["disease_genes_by_name"].get(d_primekg_name, set())
            prefix = "PD" if d_key == "parkinsons" else "T2D"
            d_pairs = build_primekg_disease_pairs(
                d_primekg_name, prefix, kg, lcc_nodes
            )
            disease_genes_dict[d_key] = d_genes
            all_cohort_pairs.extend(d_pairs)

            d_res = evaluate_disease_cohort(
                disease_key=d_key,
                disease_name=cfg["display_name"],
                mapped_pairs=d_pairs,
                disease_genes_upper=d_genes,
                kg=kg,
                ppi_context=ppi_context,
                n_null_samples=n_null,
                groq=groq,
                advocate_model=args.advocate_model,
                judge_model=args.judge_model,
                run_probe=False,  # Non-literature PrimeKG pairs skip memorization probe
                dry_graph_only=args.test_graph_only,
                kg_precompute_only=args.kg_precompute_only,
            )
            disease_bundles[d_key] = _to_results_bundle(
                d_res,
                f"PrimeKG disease_protein '{d_primekg_name}' ({d_res['gene_count']} genes, {d_res['gene_count_lcc']} in PPI LCC)",
                f"PrimeKG indication/contraindication ({len(d_pairs)} pairs)",
            )

    # 3. Export results.json (unless skipped to protect 13-disease static index)
    if not args.skip_results_json:
        kg_index = build_compact_kg_index(kg, disease_genes_dict, all_cohort_pairs)
        results_payload = {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "is_mock": False,
            "llm_completed": (groq is not None),
            "llm_models": {
                "advocate_skeptic": args.advocate_model,
                "judge": args.judge_model,
            },
            "significance_threshold_z": SIGNIFICANCE_THRESHOLD_Z,
            "primekg_mislabeled_ddi_edges": int(kg["total_ddi_rows"]),
            "diseases": disease_bundles,
            "kg_index": kg_index,
        }
        write_json(results_json_path, results_payload, compact=True)

    # 4. Export React App JSON files in public/data/
    if not args.kg_precompute_only:
        ad_evals_clean = [
            {
                "pair_id": p["pair_id"],
                "drug_a": p["drug_a"],
                "drug_b": p["drug_b"],
                "ground_truth": p["ground_truth"],
                "pmid": p["pmid"],
                "pair_source": p.get("pair_source", ""),
                "benchmark_tier": p.get("benchmark_tier", "Tier 1"),
                "memorization_recalled": p["memorization_recalled"],
                "ddi_flag": p["ddi_flag"],
                "network_metrics": p["network_metrics"],
                "subgraph": p["subgraph"],
                "advocate_claims": p["advocate_claims"],
                "skeptic_claims": p["skeptic_claims"],
                "verdicts": p["verdicts"],
            }
            for p in ad_res["pair_evaluations"]
        ]
        mem_rate = round(
            sum(1 for p in ad_evals_clean if p["memorization_recalled"])
            / max(1, len(ad_evals_clean)),
            4,
        )
        tier1_pairs = [p for p in ad_evals_clean if p.get("benchmark_tier", "Tier 1") == "Tier 1"]
        tier1_raw = [pr for pr in ad_pairs if pr.get("benchmark_tier", "Tier 1") == "Tier 1"]
        arms_t1, _ = evaluate_four_arms(
            tier1_pairs, tier1_raw, kg, ad_genes_upper, llm_completed=(groq is not None)
        )
        summary_metrics = {
            "is_mock": False,
            "dataset_stats": {
                "raw_rows": raw_rows_count,
                "corrupted_rows_removed": corrupted_removed,
                "clean_primekg_mapped_pairs": len(tier1_pairs),
                "tier2_balanced_pairs": len(ad_evals_clean),
                "primekg_mislabeled_ddi_edges": int(kg["total_ddi_rows"]),
                "memorization_probe_rate": mem_rate,
            },
            "arms": ad_res["arms"],
            "arms_tier1": arms_t1,
            "arms_tier2": ad_res["arms"],
        }
        null_distribution = {
            "is_mock": False,
            "significance_threshold_z": SIGNIFICANCE_THRESHOLD_Z,
            "raw_path_summary": ad_res["raw_path_summary"],
            "pairs": [
                {
                    "pair_id": p["pair_id"],
                    "label": f"{p['drug_a']} + {p['drug_b']}",
                    "ground_truth": p["ground_truth"],
                    "benchmark_tier": p.get("benchmark_tier", "Tier 1"),
                    "raw_shortest_path": float(p["network_metrics"]["shortest_path_length"]),
                    "proximity_z": float(ad_res["pair_net_metrics"][p["pair_id"]]["pair_proximity_z"]),
                    "separation_sab": float(p["network_metrics"]["separation_sab"]),
                    "significant": bool(
                        ad_res["pair_net_metrics"][p["pair_id"]]["pair_proximity_z"]
                        < SIGNIFICANCE_THRESHOLD_Z
                        and p["network_metrics"]["shortest_path_length"] > 0
                    ),
                }
                for p in ad_evals_clean
            ],
        }

        write_json(out_dir / "summary_metrics.json", summary_metrics)
        write_json(out_dir / "pair_evaluations.json", ad_evals_clean)
        write_json(out_dir / "null_distribution.json", null_distribution)

        human_path = out_dir / "human_claim_audit.json"
        if args.preserve_human_audit and human_path.exists():
            print(f"Preserved existing human-audited claims file: {human_path}")
        else:
            human_claim_audit = sample_human_claim_audit(
                tier1_pairs or ad_evals_clean, sample_size=HUMAN_AUDIT_SAMPLE_SIZE
            )
            write_json(human_path, human_claim_audit)
        print("\nExported public/data JSONs (is_mock=false)!")
    else:
        print("\nPrecomputed PrimeKG multi-disease results.json (public/data/*.json untouched).")


if __name__ == "__main__":
    main()
