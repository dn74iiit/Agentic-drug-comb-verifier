#!/usr/bin/env python3
"""
Blind PubMed + Groq RAG Claim Verifier (Goal 2)
===============================================
Resolves PrimeKG `Unverifiable` triples without leaking ground-truth pair labels:
  1. Applies the 30 human-audited verdicts (`human_claim_audit.json`) as ground
     truth on final merge, while ALSO running blind PubMed + Groq verification on
     all 23 human-audited `Unverifiable` claims to log exact agreement metrics.
  2. Queries NCBI PubMed E-utilities (`esearch` + `efetch`, top 3 abstracts) and
     classifies triples via parallel Groq calls (`openai/gpt-oss-120b`,
     `temperature=0.1`, `MAX_WORKERS=4` + exponential backoff & `Retry-After`).
  3. CRITICAL BLINDNESS RULE: Only `(subject, predicate, object)` + retrieved
     PubMed abstracts enter the prompt — never partner drugs or Pos/Neg labels.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from sklearn.metrics import cohen_kappa_score

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
VERIFIER_MODEL = "openai/gpt-oss-120b"
MAX_WORKERS = 4
MIN_NCBI_INTERVAL_SEC = 0.38
MIN_GROQ_DISPATCH_SEC = 3.2
MAX_RETRIES = 8

try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except Exception:
    SSL_CTX = ssl.create_default_context()

NCBI_LOCK = threading.Lock()
_LAST_NCBI_TS = 0.0

GROQ_DISPATCH_LOCK = threading.Lock()
_LAST_GROQ_TS = 0.0

CACHE_LOCK = threading.RLock()


def norm_triple_key(subj: str, rel: str, obj: str) -> str:
    def _n(x: str) -> str:
        return re.sub(r"\s+", " ", str(x).strip().lower())
    return f"{_n(subj)}|||{_n(rel)}|||{_n(obj)}"


def parse_triple_text(triple_text: str) -> tuple[str, str, str]:
    inner = str(triple_text).strip().strip("()")
    parts = [p.strip() for p in inner.split(",")]
    if len(parts) >= 3:
        return parts[0], parts[1], ", ".join(parts[2:])
    return inner, "relates_to", ""


def _entity_variants(entity: str) -> list[str]:
    raw = str(entity).strip()
    no_par = re.sub(r"\s*\([^)]*\)", "", raw).strip()
    in_par = [p.strip() for p in re.findall(r"\(([^)]+)\)", raw) if len(p.strip()) >= 2]
    variants = []
    for cand in [no_par, raw, *in_par]:
        clean = re.sub(r"[^A-Za-z0-9\-\s/]+", " ", cand).strip()
        if clean and clean not in variants:
            variants.append(clean)
    return variants[:3]


def _ncbi_fetch_bytes(url: str, timeout: int = 20, retries: int = 3) -> bytes:
    global _LAST_NCBI_TS
    last_err: Exception | None = None
    for attempt in range(retries):
        with NCBI_LOCK:
            now = time.time()
            wait = MIN_NCBI_INTERVAL_SEC - (now - _LAST_NCBI_TS)
            if wait > 0:
                time.sleep(wait)
            _LAST_NCBI_TS = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "AD-Combo-BlindRAG/1.0"})
            with urllib.request.urlopen(req, context=SSL_CTX, timeout=timeout) as resp:
                return resp.read()
        except Exception as err:
            last_err = err
            time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(f"NCBI request failed: {last_err}")


def extract_relevant_sentences(abstract: str, subj: str, obj: str, max_chars: int = 900) -> str:
    sents = re.split(r"(?<=[.!?])\s+", abstract)
    s_vars = [v.lower() for v in _entity_variants(subj)]
    o_vars = [v.lower() for v in _entity_variants(obj)]
    both = [s for s in sents if any(sv in s.lower() for sv in s_vars) and any(ov in s.lower() for ov in o_vars)]
    either = [s for s in sents if s not in both and (any(sv in s.lower() for sv in s_vars) or any(ov in s.lower() for ov in o_vars))]
    chosen = (both + either + sents)[:3]
    text = " ".join(chosen).strip()
    return text[:max_chars] + ("..." if len(text) > max_chars else "")


def fetch_pubmed_abstracts(
    subj: str,
    obj: str,
    pubmed_cache: dict[str, Any],
    pubmed_cache_path: Path,
    limit: int = 3,
) -> list[dict[str, str]]:
    cache_key = f"{subj.strip().lower()}|||{obj.strip().lower()}"
    with CACHE_LOCK:
        if cache_key in pubmed_cache:
            return pubmed_cache[cache_key]

    s_vars = _entity_variants(subj)
    o_vars = _entity_variants(obj)
    if not s_vars or not o_vars:
        return []

    s_q = " OR ".join(f'"{v}"[Title/Abstract]' for v in s_vars[:2])
    o_q = " OR ".join(f'"{v}"[Title/Abstract]' for v in o_vars[:2])
    queries = [
        f"({s_q}) AND ({o_q})",
        f"{s_vars[0]}[Title/Abstract] AND {o_vars[0]}[Title/Abstract]",
    ]

    pmids: list[str] = []
    for term in queries:
        try:
            params = urllib.parse.urlencode(
                {"db": "pubmed", "term": term, "retmode": "json", "retmax": limit, "sort": "relevance"}
            )
            data = json.loads(_ncbi_fetch_bytes(f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?{params}").decode("utf-8"))
            pmids = data.get("esearchresult", {}).get("idlist", [])
            if pmids:
                break
        except Exception:
            continue

    results: list[dict[str, str]] = []
    if pmids:
        try:
            efetch_params = urllib.parse.urlencode({"db": "pubmed", "id": ",".join(pmids), "retmode": "xml"})
            root = ET.fromstring(_ncbi_fetch_bytes(f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?{efetch_params}"))
            for art in root.findall(".//PubmedArticle"):
                pmid_el = art.find(".//MedlineCitation/PMID")
                pmid = pmid_el.text.strip() if pmid_el is not None and pmid_el.text else ""
                title_el = art.find(".//Article/ArticleTitle")
                title = "".join(title_el.itertext()).strip() if title_el is not None else ""
                abs_parts = [
                    "".join(a.itertext()).strip()
                    for a in art.findall(".//Article/Abstract/AbstractText")
                    if "".join(a.itertext()).strip()
                ]
                abstract = " ".join(abs_parts) if abs_parts else ""
                excerpt = extract_relevant_sentences(abstract or title, subj, obj)
                if pmid:
                    results.append({"pmid": pmid, "title": title[:220], "excerpt": excerpt})
        except Exception:
            pass

    with CACHE_LOCK:
        pubmed_cache[cache_key] = results
        tmp = pubmed_cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(pubmed_cache, indent=1), encoding="utf-8")
        os.replace(tmp, pubmed_cache_path)

    return results


def _extract_json(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    cleaned = text.strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if m:
        cleaned = m.group(1).strip()
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    m2 = re.search(r"\{[\s\S]*\}", cleaned)
    if m2:
        try:
            obj = json.loads(m2.group(0))
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            return None
    return None


def verify_triple_blind_groq(
    subj: str,
    rel: str,
    obj: str,
    abstracts: list[dict[str, str]],
    api_key: str,
    rag_cache: dict[str, Any],
    rag_cache_path: Path,
) -> dict[str, str]:
    """
    Classify a single triple strictly from `(subj, rel, obj)` + retrieved PubMed abstracts.
    BLINDNESS INVARIANT: No drug pair partner or AD label ever enters this function.
    """
    tkey = norm_triple_key(subj, rel, obj)
    with CACHE_LOCK:
        if tkey in rag_cache:
            return rag_cache[tkey]

    if not abstracts:
        res = {
            "status": "Unsupported",
            "pmid": "",
            "rationale": "No PubMed abstract retrieved co-mentioning both entities.",
        }
        with CACHE_LOCK:
            rag_cache[tkey] = res
            tmp = rag_cache_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(rag_cache, indent=1), encoding="utf-8")
            os.replace(tmp, rag_cache_path)
        return res

    abs_block = "\n".join(
        f"[PMID {a['pmid']}] {a['title']} | {a['excerpt']}"
        for a in abstracts[:3]
    )

    sys_prompt = (
        "Strict biomedical triple verifier. Classify ONLY from provided PubMed abstracts:\n"
        "- Supported: abstracts explicitly confirm this relationship and direction/polarity.\n"
        "- Refuted: abstracts explicitly contradict the claim or state the opposite direction (e.g. activates vs inhibits).\n"
        "- Unsupported: abstracts are inconclusive, show only indirect downstream effects, confuse fusion entities/acronyms, or lack direct evidence.\n"
        'JSON only: {"status":"Supported|Refuted|Unsupported","pmid":"best_pmid_or_empty","rationale":"<=20 words"}'
    )
    user_prompt = (
        f"Claim triple: ({subj}, {rel}, {obj})\n"
        f"PubMed abstracts:\n{abs_block}"
    )

    payload = json.dumps(
        {
            "model": VERIFIER_MODEL,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.1,
            "max_tokens": 240,
            "reasoning_effort": "low",
            "response_format": {"type": "json_object"},
        }
    ).encode("utf-8")

    global _LAST_GROQ_TS
    raw_content = ""
    for attempt in range(1, MAX_RETRIES + 1):
        with GROQ_DISPATCH_LOCK:
            now = time.time()
            wait = MIN_GROQ_DISPATCH_SEC - (now - _LAST_GROQ_TS)
            if wait > 0:
                time.sleep(wait)
            _LAST_GROQ_TS = time.time()

        req = urllib.request.Request(
            GROQ_API_URL,
            data=payload,
            method="POST",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": "AD-Combo-BlindRAG/1.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=45, context=SSL_CTX) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            raw_content = str((body.get("choices") or [{}])[0].get("message", {}).get("content") or "")
            break
        except urllib.error.HTTPError as err:
            if err.code == 429:
                ra = err.headers.get("retry-after") or err.headers.get("Retry-After")
                try:
                    wait_s = max(float(ra) + 0.5, 4.0)
                except (TypeError, ValueError):
                    wait_s = min(60.0, (2.0 ** attempt) + random.uniform(0.2, 1.0))
                time.sleep(wait_s)
                continue
            if err.code in {500, 502, 503, 504} and attempt < MAX_RETRIES:
                time.sleep(min(30.0, 2.0 ** attempt))
                continue
            if err.code == 400 and attempt == 1:
                # Retry without optional fields
                p_obj = json.loads(payload.decode("utf-8"))
                p_obj.pop("reasoning_effort", None)
                p_obj.pop("response_format", None)
                payload = json.dumps(p_obj).encode("utf-8")
                continue
            raw_content = ""
            break
        except Exception:
            time.sleep(min(20.0, 1.5 * attempt))
            continue

    parsed = _extract_json(raw_content) or {}
    st_raw = str(parsed.get("status", "Unsupported")).strip().lower()
    if st_raw.startswith("sup"):
        status = "Supported"
    elif st_raw.startswith("ref") or st_raw.startswith("con"):
        status = "Refuted"
    else:
        status = "Unsupported"

    pmid_out = re.sub(r"[^0-9]", "", str(parsed.get("pmid", "")))
    if not pmid_out and status != "Unsupported" and abstracts:
        pmid_out = abstracts[0]["pmid"]

    res = {
        "status": status,
        "pmid": pmid_out,
        "rationale": str(parsed.get("rationale", "")).strip() or "Classified blindly from top PubMed abstracts.",
    }
    with CACHE_LOCK:
        rag_cache[tkey] = res
        tmp = rag_cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(rag_cache, indent=1), encoding="utf-8")
        os.replace(tmp, rag_cache_path)
    return res


def map_human_status_to_rag(hs: str) -> str:
    low = str(hs).strip().lower()
    if low in {"supported", "true"}:
        return "Supported"
    if low in {"refuted", "contradicted", "false"}:
        return "Refuted"
    return "Unsupported"


def extract_pmid_from_url(url: str) -> str:
    m = re.search(r"(\d{6,9})", str(url or ""))
    return m.group(1) if m else ""


def main() -> None:
    ap = argparse.ArgumentParser(description="Blind PubMed + Groq RAG Verifier for PrimeKG Unverifiable claims.")
    ap.add_argument("--pairs", required=True, help="Input pair_evaluations.json containing claims with kg_status")
    ap.add_argument("--human-audit", default="ad-combo-explorer/public/data/human_claim_audit.json")
    ap.add_argument("--cache-dir", default="pipeline_cache")
    ap.add_argument("--out-resolutions", default="data/rag_claim_resolutions.json")
    ap.add_argument("--out-validation", default="data/pubmed_rag_validation.json")
    ap.add_argument("--out-pairs", default="", help="Optional path to write updated pairs with rag_status fields")
    ap.add_argument("--max-workers", type=int, default=MAX_WORKERS)
    args = ap.parse_args()

    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GROQ_API_KEY environment variable must be set.")

    pairs = json.loads(Path(args.pairs).read_text(encoding="utf-8"))
    human_rows = json.loads(Path(args.human_audit).read_text(encoding="utf-8"))

    cache_dir = Path(args.cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    pubmed_cache_path = cache_dir / "pubmed_rag_cache.json"
    rag_cache_path = cache_dir / "rag_verifier_cache.json"

    pubmed_cache = json.loads(pubmed_cache_path.read_text(encoding="utf-8")) if pubmed_cache_path.exists() else {}
    rag_cache = json.loads(rag_cache_path.read_text(encoding="utf-8")) if rag_cache_path.exists() else {}

    # 1. Index human-audited ground truth verdicts (30 graded rows: 7 KG Supported + 23 KG Unverifiable)
    human_by_id: dict[str, dict[str, str]] = {}
    human_by_tkey: dict[str, dict[str, str]] = {}
    human_23_unv: list[dict[str, Any]] = []

    for h in human_rows:
        hs = str(h.get("human_status", "Pending")).strip()
        if hs == "Pending":
            continue
        subj, rel, obj = parse_triple_text(h["triple_text"])
        tkey = norm_triple_key(subj, rel, obj)
        rec = {
            "claim_id": h["claim_id"],
            "triple_text": h["triple_text"],
            "subject": subj,
            "relation": rel,
            "object": obj,
            "tkey": tkey,
            "human_status": hs,
            "rag_label": map_human_status_to_rag(hs),
            "pmid": extract_pmid_from_url(h.get("evidence_url", "")),
        }
        human_by_id[h["claim_id"]] = rec
        human_by_tkey[tkey] = rec
        if h.get("kg_status") == "Unverifiable":
            human_23_unv.append(rec)

    # 2. Collect all unique PrimeKG Unverifiable triples from pairs + the 23 overlapping human Unverifiable triples
    unique_triples: dict[str, tuple[str, str, str]] = {}
    for p in pairs:
        for c in p["advocate_claims"] + p["skeptic_claims"]:
            if c.get("kg_status") == "Unverifiable":
                tk = norm_triple_key(c["subject"], c["relation"], c["object"])
                if tk not in unique_triples:
                    unique_triples[tk] = (c["subject"], c["relation"], c["object"])
    for rec in human_23_unv:
        if rec["tkey"] not in unique_triples:
            unique_triples[rec["tkey"]] = (rec["subject"], rec["relation"], rec["object"])

    print(f"Loaded {len(pairs)} pairs | Unique PrimeKG Unverifiable triples to resolve: {len(unique_triples)} (incl. {len(human_23_unv)} human-audited Unverifiable checks)")

    # 3. Fetch top-3 PubMed abstracts per triple (cached), then classify blindly with 4 Groq workers
    abstracts_by_tkey: dict[str, list[dict[str, str]]] = {}
    to_fetch = [(tk, s, r, o) for tk, (s, r, o) in unique_triples.items()]
    for idx, (tk, s, r, o) in enumerate(to_fetch, start=1):
        abstracts_by_tkey[tk] = fetch_pubmed_abstracts(s, o, pubmed_cache, pubmed_cache_path, limit=3)
        if idx % 30 == 0 or idx == len(to_fetch):
            n_hits = sum(1 for v in abstracts_by_tkey.values() if v)
            print(f"  PubMed E-utilities progress: {idx}/{len(to_fetch)} triples fetched ({n_hits} with >=1 abstract)")

    blind_verdicts: dict[str, dict[str, str]] = {}
    pending_groq = [(tk, s, r, o) for tk, (s, r, o) in unique_triples.items() if tk not in rag_cache]
    for tk in unique_triples:
        if tk in rag_cache:
            blind_verdicts[tk] = rag_cache[tk]

    print(f"Running Blind Groq RAG ({VERIFIER_MODEL}, temp=0.1, workers={args.max_workers}): {len(pending_groq)} uncached triples ({len(blind_verdicts)} cached)...")
    if pending_groq:
        with ThreadPoolExecutor(max_workers=args.max_workers) as ex:
            futs = {
                ex.submit(
                    verify_triple_blind_groq,
                    s,
                    r,
                    o,
                    abstracts_by_tkey[tk],
                    api_key,
                    rag_cache,
                    rag_cache_path,
                ): tk
                for tk, s, r, o in pending_groq
            }
            done_cnt = 0
            for fut in as_completed(futs):
                tk = futs[fut]
                blind_verdicts[tk] = fut.result()
                done_cnt += 1
                if done_cnt % 25 == 0 or done_cnt == len(pending_groq):
                    print(f"  Blind Groq RAG progress: {done_cnt}/{len(pending_groq)} completed")

    # 4. Compute Exact Agreement Against the 23 Human-Audited Unverifiable Claims
    y_hum = []
    y_rag = []
    confusion = Counter()
    per_claim_cmp = []
    for rec in human_23_unv:
        gv = blind_verdicts[rec["tkey"]]
        y_hum.append(rec["rag_label"])
        y_rag.append(gv["status"])
        confusion[(rec["rag_label"], gv["status"])] += 1
        per_claim_cmp.append(
            {
                "claim_id": rec["claim_id"],
                "triple_text": rec["triple_text"],
                "human_label": rec["rag_label"],
                "groq_rag_label": gv["status"],
                "groq_rag_pmid": gv["pmid"],
                "human_pmid": rec["pmid"],
                "exact_match": rec["rag_label"] == gv["status"],
            }
        )

    exact_matches = sum(1 for h, g in zip(y_hum, y_rag) if h == g)
    bin_hum = [1 if h == "Supported" else 0 for h in y_hum]
    bin_rag = [1 if g == "Supported" else 0 for g in y_rag]
    bin_matches = sum(1 for h, g in zip(bin_hum, bin_rag) if h == g)
    kappa_3 = float(cohen_kappa_score(y_hum, y_rag)) if len(set(y_hum)) > 1 or len(set(y_rag)) > 1 else 0.0
    kappa_bin = float(cohen_kappa_score(bin_hum, bin_rag)) if len(set(bin_hum)) > 1 and len(set(bin_rag)) > 1 else 0.0

    validation_report = {
        "n_overlap_unverifiable": len(human_23_unv),
        "exact_3class_agreement": round(exact_matches / max(1, len(human_23_unv)), 4),
        "exact_3class_matches": exact_matches,
        "binary_supported_agreement": round(bin_matches / max(1, len(human_23_unv)), 4),
        "binary_supported_matches": bin_matches,
        "cohen_kappa_3class": round(kappa_3, 4),
        "cohen_kappa_binary": round(kappa_bin, 4),
        "confusion_matrix": {f"{h} -> {g}": cnt for (h, g), cnt in sorted(confusion.items())},
        "per_claim": per_claim_cmp,
    }
    Path(args.out_validation).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_validation).write_text(json.dumps(validation_report, indent=2), encoding="utf-8")

    print("\n=== Blind Groq PubMed RAG vs. 23 Human-Audited Unverifiable Claims ===")
    print(f"3-Class Exact Agreement: {exact_matches}/{len(human_23_unv)} ({validation_report['exact_3class_agreement']*100:.1f}%) | Kappa={kappa_3:.3f}")
    print(f"Binary (Supported vs Not) Agreement: {bin_matches}/{len(human_23_unv)} ({validation_report['binary_supported_agreement']*100:.1f}%) | Kappa={kappa_bin:.3f}")
    print("Confusion (Human -> Blind Groq RAG):", dict(sorted(confusion.items())))

    # 5. Merge Ground Truth + Blind RAG Resolutions onto Pairs
    resolutions_out: dict[str, dict[str, Any]] = {}
    rag_dist = Counter()
    for p in pairs:
        for c in p["advocate_claims"] + p["skeptic_claims"]:
            kg_st = c.get("kg_status", "Unverifiable")
            tk = norm_triple_key(c["subject"], c["relation"], c["object"])
            cid = c["claim_id"]

            if kg_st in ("Supported", "Contradicted"):
                c["rag_status"] = kg_st
                c["rag_pmid"] = ""
                c["rag_source"] = "PrimeKG"
                c["rag_evidence"] = c.get("kg_evidence", "")
            elif cid in human_by_id or tk in human_by_tkey:
                hrec = human_by_id.get(cid) or human_by_tkey[tk]
                c["rag_status"] = hrec["rag_label"]
                c["rag_pmid"] = hrec["pmid"]
                c["rag_source"] = "Human PubMed Audit"
                c["rag_evidence"] = (
                    f"Human PubMed Audit: {hrec['rag_label']} "
                    f"(PMID {hrec['pmid']})" if hrec["pmid"] else f"Human PubMed Audit: {hrec['rag_label']}"
                )
            else:
                gv = blind_verdicts.get(tk, {"status": "Unsupported", "pmid": "", "rationale": "Not checked."})
                c["rag_status"] = gv["status"]
                c["rag_pmid"] = gv["pmid"]
                c["rag_source"] = "Blind PubMed+Groq RAG"
                pmid_s = f" [PMID {gv['pmid']}]" if gv["pmid"] else ""
                c["rag_evidence"] = f"Blind PubMed RAG: {gv['status']}{pmid_s} — {gv['rationale']}"

            resolutions_out[tk] = {
                "subject": c["subject"],
                "relation": c["relation"],
                "object": c["object"],
                "kg_status": kg_st,
                "rag_status": c["rag_status"],
                "rag_pmid": c["rag_pmid"],
                "rag_source": c["rag_source"],
                "rag_evidence": c["rag_evidence"],
            }
            rag_dist[(kg_st, c["rag_status"])] += 1

    Path(args.out_resolutions).write_text(json.dumps(resolutions_out, indent=2), encoding="utf-8")
    print("\n=== Merged Claim Resolution Counts Across All Pairs ===")
    for k, v in sorted(rag_dist.items()):
        print(f"  KG={k[0]:<13} -> RAG={k[1]:<12} : {v}")

    if args.out_pairs:
        Path(args.out_pairs).write_text(json.dumps(pairs, indent=2), encoding="utf-8")
        print(f"Updated pairs written to: {args.out_pairs}")


if __name__ == "__main__":
    main()
