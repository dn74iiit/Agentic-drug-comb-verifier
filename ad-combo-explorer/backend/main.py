"""
Optional thin FastAPI wrapper for live drug-pair evaluation (Phase 4).

Static JSON files in `public/data/` remain the primary zero-crash source for
offline presentations. Run this server only when triggering live evaluations:
    uvicorn backend.main:app --reload --port 8000
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

app = FastAPI(
    title="AD-Combo Audit & Verification API",
    version="1.0.0",
    description="Optional FastAPI wrapper around the 3-agent + PrimeKG verification pipeline.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

PAIR_EVAL_JSON = Path(__file__).resolve().parent.parent / "public" / "data" / "pair_evaluations.json"


class EvaluateRequest(BaseModel):
    drug_a: str = Field(..., min_length=1, description="First drug name or DrugBank ID")
    drug_b: str = Field(..., min_length=1, description="Second drug name or DrugBank ID")


def _lookup_cached_pair(drug_a: str, drug_b: str) -> dict[str, Any] | None:
    if not PAIR_EVAL_JSON.exists():
        return None
    pairs = json.loads(PAIR_EVAL_JSON.read_text(encoding="utf-8"))
    target = {drug_a.strip().lower(), drug_b.strip().lower()}
    for item in pairs:
        pair_set = {
            str(item.get("drug_a", "")).strip().lower(),
            str(item.get("drug_b", "")).strip().lower(),
        }
        if pair_set == target:
            return item
    return None


@app.post("/api/evaluate")
def evaluate_pair(req: EvaluateRequest) -> dict[str, Any]:
    """
    Evaluate an AD drug pair via the team's Python pipeline when available,
    falling back to a structured stub payload matching PairEvaluation schema.
    """
    drug_a = req.drug_a.strip()
    drug_b = req.drug_b.strip()

    # Hook point for team's live Parts B-E pipeline:
    # from pipeline import run_verified_evaluation
    # return run_verified_evaluation(drug_a, drug_b)

    cached = _lookup_cached_pair(drug_a, drug_b)
    if cached is not None:
        return {
            "status": "ok",
            "mode": "cached_stub",
            "evaluation": cached,
        }

    stub_eval: dict[str, Any] = {
        "pair_id": "LIVE_STUB",
        "drug_a": drug_a,
        "drug_b": drug_b,
        "ground_truth": "Negative",
        "pmid": "",
        "memorization_recalled": False,
        "ddi_flag": {
            "has_primekg_ddi_edge": False,
            "warning_text": "Stub evaluation: connect Parts B-E Python pipeline in backend/main.py for live PrimeKG DDI checks.",
        },
        "network_metrics": {
            "proximity_z_a": 0.0,
            "proximity_z_b": 0.0,
            "separation_sab": 0.0,
            "shortest_path_length": 0,
        },
        "subgraph": {
            "nodes": [
                {"id": drug_a, "type": "drug"},
                {"id": drug_b, "type": "drug"},
                {"id": "APP", "type": "ad_gene"},
            ],
            "edges": [],
        },
        "advocate_claims": [
            {
                "claim_id": "LIVE_C1",
                "subject": drug_a,
                "relation": "candidate_synergy_with",
                "object": drug_b,
                "kg_status": "Unverifiable",
                "kg_evidence": "Stub backend response: live PrimeKG + LLM agent runner is not yet wired.",
            }
        ],
        "skeptic_claims": [],
        "verdicts": {
            "llm_only": {
                "label": "Negative",
                "confidence": 0.50,
                "rationale": "Stub LLM-only verdict pending live pipeline execution.",
            },
            "llm_kg_verified": {
                "label": "Negative",
                "confidence": 0.50,
                "rationale": "Stub KG-verified verdict pending live pipeline execution.",
            },
        },
    }

    return {
        "status": "ok",
        "mode": "live_stub",
        "evaluation": stub_eval,
    }
