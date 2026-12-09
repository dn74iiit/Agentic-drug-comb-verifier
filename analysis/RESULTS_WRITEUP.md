# Agentic Drug-Combination Discovery for Alzheimer's: Results Write-up (DRAFT)

Group 12, CSE585/BIO546 Computing for Medicine. Draft prepared 9 Dec 2026 from re-running the team's repository
(`dn74iiit/Agentic-drug-comb-verifier`). Numbers below come from `run_pipeline.py`, `rebuild_dataset.py` and
`robust_eval.py`; all runs used seed 42. **Status: draft for team review. Not yet merged into the repo.**

## 1. Problem statement
Alzheimer's disease (AD) has many causes, so single-target drugs have mostly failed, and there are far too many
possible drug pairs to test in a lab. An LLM can propose promising pairs, but it can hallucinate, may have memorised the
papers it is tested on, and cannot show its reasoning is checkable.

## 2. Objective
Test one question: **does an LLM that has its mechanistic claims checked against a knowledge graph (PrimeKG)
predict which AD drug pairs work better than the same LLM without that check?**
Hypotheses: H1 (checking helps), H2 (network proximity/separation carries signal beyond plain paths),
H3 (supported claims go with correct answers), H4 (better calibration and abstention).
H3 and H4 are not evaluated here.

## 3. Dataset
- Source: Coated-LLM literature-mined pairs (Xu et al.), 280 rows, 242 papers: **250 positive, 30 negative**
  (89% positive, so "always yes" scores 89% accuracy; we report MCC, balanced accuracy and AUROC instead).
- Audit by the team: 159 rows kept; the rest were excluded as toxins/AD-inducers, non-drug interventions, multi-drug
  bundles, non-AD models, duplicates, label conflicts or a retracted paper. (The code calls these "corrupted";
  they are excluded, not corrupted.)
- Rebuilt as nested tiers (`rebuild_dataset.py`):

| Tier | Pairs | Positive | Negative |
|---|---|---|---|
| Raw | 280 | 250 | 30 |
| Audit-clean (+ one copy per duplicate group) | 171 | 155 | 16 |
| Both drugs found in PrimeKG | 57 | 50 | 7 |
| Both drugs also have network targets | **50** | 43 | **7** |

The 50-pair evaluation set is limited by PrimeKG coverage (supplements, herbal extracts, biologics and code-named
compounds are absent), not by an audit mistake.

## 4. Workflow
Drug pair -> Advocate and Skeptic agents (LLM, `gpt-oss-20b`) write structured claims -> rule-based claim checker
labels each claim Supported / Contradicted / Unverifiable against PrimeKG -> network-medicine scores (proximity z for
each drug, separation s_AB, 500 degree-matched random draws) -> Judge (`gpt-oss-120b`) produces a verdict.
Four arms: naive target-overlap baseline, KG-only (logistic regression on z_A, z_B, s_AB), LLM-only, LLM + KG verified
(logistic ranker on the KG scores, verified-claim ratio and judge probability). Grouped 5-fold CV by PMID.

## 5. Preprocessing and EDA findings
- Drug names are mapped to DrugBank IDs by exact, case-insensitive, parenthesis-stripped and synonym-table matching.
- Of 291 claims, 180 were Unverifiable, 110 Supported and 1 Contradicted. Most of the checker's output is "not in the graph".
- Class balance in the evaluated set is 43:7, with 48 distinct PMIDs for 50 pairs.
- PrimeKG's 2.67M DrugBank drug-drug edges are all labelled "synergistic interaction", so they are used only as
  safety flags, never as evidence of synergy.

## 6. Method changes made in this session
1. **Judge prompt (v1.1).** The original judge answered "Negative" for all 50 pairs (MCC 0). The prompt never defined
   "Positive", had no prior, and followed a Skeptic that is told to attack every pair. The judge now returns a
   probability `p_positive`, with a defined label and a qualitative prior (most published combination studies report
   benefit). No test labels are used in the prompt. This prior is a design choice and should be ablated.
2. **Evaluation (`robust_eval.py`).** Repeated grouped CV, bootstrap intervals, and a model-free single-feature
   permutation test as the primary signal test.

## 7. Results (n = 50; 43 positive, 7 negative)

| Arm | AUROC (95% bootstrap CI) | MCC |
|---|---|---|
| Naive target overlap | 0.51 | 0.02 |
| KG-only | 0.25 (0.01-0.43) | -0.22 |
| LLM-only, new prompt | 0.49 (0.17-0.80) | +0.21 |
| LLM + KG verified | 0.17 (0.00-0.20) | -0.28 |
| *LLM-only, original prompt* | *0.71 (0.51-0.87)* | *0.00* |

Model-free tests of each feature against the labels (two-sided permutation p): proximity z_A 0.44, z_B 0.55,
separation s_AB 0.81, verified-claim ratio 0.97, KG-judge probability 0.83, LLM-only probability 0.93.
**No feature is distinguishable from chance.**

New judge behaviour: LLM-only predicts 44 Positive / 6 Negative and catches 2 of the 7 true negatives (and makes 4
wrong Negative calls). The KG-aware judge says Negative for 27 of 50 pairs, apparently treating Unverifiable claims as evidence against the pair.

## 8. Interpretation
- **H1 (checking helps): not supported.** LLM + KG is not better than LLM-only, and is worse on these data.
- **H2 (proximity/separation carry signal): not supported.** All three network features are at chance on their own.
- The earlier LLM-only AUROC of 0.71 (p = 0.058) did not reproduce with the new prompt (0.49). Treat it as noise, not a finding.
- **CV AUROC below 0.5 is not evidence of an inverted signal.** When a feature has roughly no association with the labels,
  leave-fold-out CV drives AUROC to about 0.36 on average (checked by shuffling labels and conditioning on a raw
  AUROC of 0.45-0.55). The observed 0.17-0.28 values are in that regime. Report the model-free tests, not the CV AUROC, as the signal test.
- A clear negative result is a valid outcome, but this one is also **low-powered**: seven negatives cannot rule out a modest real effect.

## 9. Limitations
- Only 7 negatives; one LLM run per pair; one seed; free-tier open-weight models, not the models in the original paper.
- Evaluation covers PrimeKG-mappable pairs only (50 of 171 clean pairs), which skews toward well-studied drugs.
- Memantine and Donepezil appear in 4 pairs each, so pairs are not independent; grouping by shared drug did not change conclusions.
- The judge prior is hand-written. Run-to-run LLM variability was not measured.
- The team's 13-disease and 1.15M-combination site extension has no ground truth and is graph scores only. It should not be
  described as verified predictions or "safe" combinations.
- Not yet checked: whether Coated-LLM's licence allows redistributing its data; secrets scan of the full git history.
- Deck vs code mismatches to resolve: 500 null draws in code vs 1,000 in the deck; no Research/RAG agent, calibration
  or abstention implemented; Reviewer is called Judge in code.

## 10. Next steps
1. Repeat the judge several times per pair to measure sampling noise, and ablate the prior sentence.
2. If more power is wanted, add PrimeKG-derived negatives (indicated vs contraindicated) as a clearly separate analysis.
3. Decide whether to implement or drop the promised RAG, calibration and abstention before the final presentation.
4. Replace "Safe Medicine" wording on the site and add a medical disclaimer.
5. Fill parts D (verification and scoring) and E (evaluation and analysis) in the contributions slide.

## Reproduce
```bash
python rebuild_dataset.py                       # tiers -> data/rebuilt_dataset.json
python robust_eval.py                           # saved results
GROQ_API_KEY=... python run_pipeline.py --diseases alzheimers --output-dir OUT --results-json OUT/results.json --cache-dir CACHE
python robust_eval.py --pairs OUT/pair_evaluations.json
```
Requires `data/primekg/kg.csv` (Harvard Dataverse, ~980 MB) and `data/coated_llm/Agora-gene-list.csv`.
