# AD-Combo Audit & Verification Explorer

Static JSON-first scientific web application for auditing **Coated-LLM** and evaluating a **3-agent + Knowledge Graph (PrimeKG) verification pipeline** for Alzheimer's Disease (AD) drug-combination prediction.

## Quick Start (Offline-Ready)

```bash
cd ad-combo-explorer
npm install
npm run dev
```

Open `http://localhost:5173`. All 4 views load directly from `public/data/*.json` with zero backend dependency.

## Data Files (`public/data/`)

- `summary_metrics.json`: Dataset cleanup counts, 4-arm evaluation metrics, and memorization probe rate.
- `audit_dataset.json`: 280 Coated-LLM rows with manual audit statuses (`Kept`, `Non-AD`, `Retracted`, `Non-Drug/Toxin`, `Duplicate`, `Label Conflict`) and PrimeKG mapping flags.
- `pair_evaluations.json`: Per-pair Advocate/Skeptic triples, KG verification evidence, DrugBank DDI safety flags, network proximity/separation metrics, subgraphs, and verdicts.
- `human_claim_audit.json`: Claim-level human faithfulness audit table with interactive grading and JSON export.
- `null_distribution.json`: Raw shortest-path distances vs. degree-matched null proximity `z`-scores.

When `is_mock: true` is present, the header displays `MOCK DATA — REPLACE public/data/*.json`.

## Optional Live Evaluation Backend (Phase 4)

```bash
cd ad-combo-explorer
uvicorn backend.main:app --reload --port 8000
```

Exposes `POST /api/evaluate` and degrades cleanly to Static JSON Mode whenever offline.
