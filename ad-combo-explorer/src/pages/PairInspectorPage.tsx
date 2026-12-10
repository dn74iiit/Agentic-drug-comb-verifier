import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  Brain,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  GitCompare,
  Network,
  Scale,
  Search,
  ShieldCheck,
} from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { SubgraphSVG } from '../components/SubgraphSVG';
import type { AgentClaim, PairEvaluation } from '../types/schema';

interface PairInspectorPageProps {
  pairs: PairEvaluation[];
  initialPairId?: string;
  significanceThresholdZ?: number;
}

type PairFilter =
  | 'All'
  | 'Positive'
  | 'Negative'
  | 'Tier 1 (Lit)'
  | 'Tier 2 (Balanced Controls)'
  | 'Disagreement: LLM vs KG-Verified'
  | 'DDI Flagged';

const FILTER_OPTIONS: PairFilter[] = [
  'All',
  'Positive',
  'Negative',
  'Tier 1 (Lit)',
  'Tier 2 (Balanced Controls)',
  'Disagreement: LLM vs KG-Verified',
  'DDI Flagged',
];

function ClaimCard({ claim }: { claim: AgentClaim }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 transition-colors hover:bg-white">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="font-mono text-xs sm:text-sm font-medium text-slate-900">
          <span className="text-slate-400 mr-1.5">{claim.claim_id}</span>
          <span>({claim.subject}, </span>
          <span className="text-sky-700 font-semibold">{claim.relation}</span>
          <span>, {claim.object})</span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <StatusBadge label={claim.kg_status} size="sm" />
          {claim.rag_status && (
            <span className="inline-flex items-center gap-1">
              <StatusBadge label={claim.rag_status} size="sm" />
              {claim.rag_pmid && /^\d+$/.test(claim.rag_pmid) && (
                <a
                  href={`https://pubmed.ncbi.nlm.nih.gov/${claim.rag_pmid}/`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-0.5 rounded border border-sky-200 bg-sky-50 px-1.5 py-0.5 font-mono text-[10px] font-medium text-sky-800 hover:bg-sky-100"
                >
                  PMID {claim.rag_pmid}
                  <ExternalLink className="h-2.5 w-2.5" />
                </a>
              )}
            </span>
          )}
        </div>
      </div>

      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-slate-600 hover:text-slate-900"
      >
        {expanded ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
        <span>{expanded ? 'Hide Evidence' : 'Show KG + PubMed Evidence'}</span>
      </button>

      {expanded && (
        <div className="mt-2 space-y-1.5 rounded-md border border-slate-200 bg-white px-3 py-2 font-mono text-xs text-slate-700">
          <div>
            <span className="font-semibold text-slate-500">PrimeKG: </span>
            {claim.kg_evidence}
          </div>
          {claim.rag_evidence && (
            <div className="border-t border-slate-100 pt-1.5">
              <span className="font-semibold text-sky-700">
                {claim.rag_source || 'PubMed RAG'}:{' '}
              </span>
              {claim.rag_evidence}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function PairInspectorPage({
  pairs,
  initialPairId,
  significanceThresholdZ = -1.65,
}: PairInspectorPageProps) {
  const [filter, setFilter] = useState<PairFilter>('All');
  const [dropdownQuery, setDropdownQuery] = useState('');
  const [selectedPairId, setSelectedPairId] = useState<string>(
    initialPairId ?? pairs[0]?.pair_id ?? ''
  );

  const filteredPairs = useMemo(() => {
    const q = dropdownQuery.trim().toLowerCase();
    return pairs.filter((pair) => {
      if (filter === 'Positive' && pair.ground_truth !== 'Positive') return false;
      if (filter === 'Negative' && pair.ground_truth !== 'Negative') return false;
      if (filter === 'Tier 1 (Lit)' && (pair.benchmark_tier ?? 'Tier 1') !== 'Tier 1') return false;
      if (filter === 'Tier 2 (Balanced Controls)' && pair.benchmark_tier !== 'Tier 2') return false;
      if (
        filter === 'Disagreement: LLM vs KG-Verified' &&
        pair.verdicts.llm_only.label === pair.verdicts.llm_kg_verified.label
      ) {
        return false;
      }
      if (filter === 'DDI Flagged' && !pair.ddi_flag.has_primekg_ddi_edge) return false;
      if (q) {
        const hay = `${pair.pair_id} ${pair.drug_a} ${pair.drug_b} ${pair.pmid}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [pairs, filter, dropdownQuery]);

  const selectedPair =
    filteredPairs.find((p) => p.pair_id === selectedPairId) ??
    filteredPairs[0] ??
    pairs[0];

  if (!selectedPair) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-600">
        No evaluated drug pairs found in <code className="font-mono">pair_evaluations.json</code>.
      </div>
    );
  }

  const verdictFlipped =
    selectedPair.verdicts.llm_only.label !== selectedPair.verdicts.llm_kg_verified.label;

  return (
    <div className="space-y-6">
      {/* Pair Selector Bar */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex flex-1 flex-wrap items-center gap-3">
            <div className="relative w-full sm:w-56">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                type="text"
                value={dropdownQuery}
                onChange={(e) => setDropdownQuery(e.target.value)}
                placeholder="Search pair or PMID..."
                className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-sky-500 focus:outline-none"
              />
            </div>

            <select
              aria-label="Select evaluated drug pair"
              value={selectedPair.pair_id}
              onChange={(e) => setSelectedPairId(e.target.value)}
              className="flex-1 min-w-[260px] rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-900 focus:border-sky-500 focus:outline-none"
            >
              {filteredPairs.length === 0 ? (
                <option value="">No pairs match filter</option>
              ) : (
                filteredPairs.map((p) => (
                  <option key={p.pair_id} value={p.pair_id}>
                    {p.pair_id}: {p.drug_a} + {p.drug_b} ({p.ground_truth} · PMID {p.pmid})
                  </option>
                ))
              )}
            </select>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-medium ${
                selectedPair.memorization_recalled
                  ? 'border-purple-200 bg-purple-50 text-purple-800'
                  : 'border-slate-200 bg-slate-100 text-slate-700'
              }`}
            >
              <Brain className="h-3.5 w-3.5" />
              Memorization Probe: {selectedPair.memorization_recalled ? 'Recalled' : 'Clean'}
            </span>

            <span className="inline-flex items-center rounded-full border border-slate-200 bg-slate-100 px-2.5 py-1 font-mono font-medium text-slate-700">
              {selectedPair.benchmark_tier === 'Tier 2'
                ? 'Tier 2 CNS Control'
                : selectedPair.pair_source?.includes('Failed AD Clinical Trial')
                  ? 'Tier 1 · Failed RCT'
                  : 'Tier 1 Lit'}
            </span>

            {selectedPair.pmid && (/^\d+$/.test(selectedPair.pmid) ? (
              <a
                href={`https://pubmed.ncbi.nlm.nih.gov/${selectedPair.pmid}/`}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 rounded-full border border-sky-200 bg-sky-50 px-2.5 py-1 font-mono font-medium text-sky-800 hover:bg-sky-100"
              >
                <span>PMID {selectedPair.pmid}</span>
                <ExternalLink className="h-3 w-3" />
              </a>
            ) : (
              <span className="inline-flex items-center rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 font-mono text-slate-600">
                {selectedPair.pmid}
              </span>
            ))}
          </div>
        </div>

        {/* Filter Chips */}
        <div className="flex flex-wrap items-center gap-2">
          {FILTER_OPTIONS.map((opt) => {
            const active = filter === opt;
            return (
              <button
                key={opt}
                type="button"
                onClick={() => setFilter(opt)}
                className={`rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
                  active
                    ? 'border-slate-900 bg-slate-900 text-white'
                    : 'border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100'
                }`}
              >
                {opt}
              </button>
            );
          })}
          <span className="ml-auto text-xs font-mono text-slate-500">
            {filteredPairs.length} / {pairs.length} pairs shown
          </span>
        </div>
      </section>

      {/* DDI Safety Banner */}
      {selectedPair.ddi_flag.has_primekg_ddi_edge && (
        <section
          role="alert"
          className="rounded-xl border border-amber-300 bg-amber-50 p-4 shadow-sm"
        >
          <div className="flex items-start gap-3">
            <AlertTriangle className="h-5 w-5 text-amber-700 shrink-0 mt-0.5" />
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-sm font-bold text-amber-950">
                  PrimeKG DrugBank DDI Safety Flag Triggered
                </h3>
                <StatusBadge label="DDI" variant="amber" size="sm" />
              </div>
              <p className="text-sm text-amber-900">
                {selectedPair.ddi_flag.warning_text}
              </p>
              <p className="text-xs text-amber-800">
                Audit Fix Applied: PrimeKG <code className="font-mono">drug_drug</code> edges are never treated as positive synergy evidence because all 2.67M DrugBank DDI rows were hardcoded as <code className="font-mono">'synergistic interaction'</code> in <code className="font-mono">build_graph.ipynb:L832</code>.
              </p>
            </div>
          </div>
        </section>
      )}

      {/* Two-Column Debate Panel */}
      <section className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="mb-4 flex items-center justify-between border-b border-slate-100 pb-3">
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-5 w-5 text-emerald-600" />
              <h2 className="text-base font-semibold text-slate-900">
                Advocate Agent Claims
              </h2>
            </div>
            <span className="font-mono text-xs text-slate-500">
              {selectedPair.advocate_claims.length} triple(s)
            </span>
          </div>
          <div className="space-y-3">
            {selectedPair.advocate_claims.map((claim) => (
              <ClaimCard key={claim.claim_id} claim={claim} />
            ))}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="mb-4 flex items-center justify-between border-b border-slate-100 pb-3">
            <div className="flex items-center gap-2">
              <Scale className="h-5 w-5 text-rose-600" />
              <h2 className="text-base font-semibold text-slate-900">
                Skeptic Agent Claims
              </h2>
            </div>
            <span className="font-mono text-xs text-slate-500">
              {selectedPair.skeptic_claims.length} triple(s)
            </span>
          </div>
          <div className="space-y-3">
            {selectedPair.skeptic_claims.map((claim) => (
              <ClaimCard key={claim.claim_id} claim={claim} />
            ))}
          </div>
        </div>
      </section>

      {/* Network Math & Subgraph Panel */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Network className="h-5 w-5 text-sky-600" />
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Network Medicine Proximity &amp; PrimeKG Subgraph
              </h2>
              <p className="text-xs text-slate-600">
                Degree-matched null z-scores (Cheng et al. 2019): proximity z &lt; {significanceThresholdZ} indicates AD-module closeness; s_AB ≥ 0 indicates target separation.
              </p>
            </div>
          </div>

          {/* Metric Pills */}
          <div className="flex flex-wrap items-center gap-2">
            <div
              className={`rounded-lg border px-3 py-1.5 font-mono text-xs ${
                selectedPair.network_metrics.proximity_z_a < significanceThresholdZ
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                  : 'border-amber-200 bg-amber-50 text-amber-900'
              }`}
            >
              z<sub>A</sub> ({selectedPair.drug_a}):{' '}
              <strong>{selectedPair.network_metrics.proximity_z_a.toFixed(2)}</strong>
            </div>
            <div
              className={`rounded-lg border px-3 py-1.5 font-mono text-xs ${
                selectedPair.network_metrics.proximity_z_b < significanceThresholdZ
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
                  : 'border-amber-200 bg-amber-50 text-amber-900'
              }`}
            >
              z<sub>B</sub> ({selectedPair.drug_b}):{' '}
              <strong>{selectedPair.network_metrics.proximity_z_b.toFixed(2)}</strong>
            </div>
            <div
              className={`rounded-lg border px-3 py-1.5 font-mono text-xs ${
                selectedPair.network_metrics.separation_sab >= 0
                  ? 'border-sky-200 bg-sky-50 text-sky-900'
                  : 'border-rose-200 bg-rose-50 text-rose-900'
              }`}
            >
              s<sub>AB</sub>: <strong>{selectedPair.network_metrics.separation_sab.toFixed(2)}</strong>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-100 px-3 py-1.5 font-mono text-xs text-slate-800">
              Shortest Path: <strong>{selectedPair.network_metrics.shortest_path_length}</strong>
            </div>
          </div>
        </div>

        <SubgraphSVG
          nodes={selectedPair.subgraph.nodes}
          edges={selectedPair.subgraph.edges}
          drugA={selectedPair.drug_a}
          drugB={selectedPair.drug_b}
        />
      </section>

      {/* Side-by-Side Verdict Card */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <GitCompare className="h-5 w-5 text-slate-700" />
            <h2 className="text-base font-semibold text-slate-900">
              Reviewer Verdict Comparison
            </h2>
          </div>
          {verdictFlipped ? (
            <StatusBadge label="KG Verification Flipped Verdict" variant="blue" size="md" />
          ) : (
            <StatusBadge label="Confidence Calibrated by KG" variant="slate" size="md" />
          )}
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          {/* LLM-Only */}
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                LLM-Only (No KG)
              </span>
              <StatusBadge label={selectedPair.verdicts.llm_only.label} />
            </div>
            <div className="space-y-1">
              <div className="flex justify-between text-xs font-mono text-slate-700">
                <span>Confidence</span>
                <span>{(selectedPair.verdicts.llm_only.confidence * 100).toFixed(0)}%</span>
              </div>
              <div className="h-2 w-full rounded-full bg-slate-200 overflow-hidden">
                <div
                  className="h-full bg-slate-600 rounded-full"
                  style={{ width: `${selectedPair.verdicts.llm_only.confidence * 100}%` }}
                />
              </div>
            </div>
            <p className="text-sm text-slate-700 leading-relaxed">
              {selectedPair.verdicts.llm_only.rationale}
            </p>
            {typeof selectedPair.verdicts.llm_only.p_positive === 'number' && (
              <div className="pt-1 font-mono text-[11px] text-slate-500">
                3-pass mean p_pos = {selectedPair.verdicts.llm_only.p_positive.toFixed(2)}
                {selectedPair.verdicts.llm_only.p_positive_passes &&
                  ` [${selectedPair.verdicts.llm_only.p_positive_passes.map((v) => v.toFixed(2)).join(', ')}]`}
              </div>
            )}
          </div>

          {/* LLM + KG Verified */}
          <div className="rounded-xl border-2 border-sky-200 bg-sky-50/40 p-4 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wider text-sky-900">
                LLM + KG + PubMed RAG
              </span>
              <StatusBadge label={selectedPair.verdicts.llm_kg_verified.label} />
            </div>
            <div className="space-y-1">
              <div className="flex justify-between text-xs font-mono text-slate-800">
                <span>Calibrated Confidence</span>
                <span>{(selectedPair.verdicts.llm_kg_verified.confidence * 100).toFixed(0)}%</span>
              </div>
              <div className="h-2 w-full rounded-full bg-sky-100 overflow-hidden">
                <div
                  className="h-full bg-sky-600 rounded-full"
                  style={{ width: `${selectedPair.verdicts.llm_kg_verified.confidence * 100}%` }}
                />
              </div>
            </div>
            <p className="text-sm text-slate-800 leading-relaxed">
              {selectedPair.verdicts.llm_kg_verified.rationale}
            </p>
            {typeof selectedPair.verdicts.llm_kg_verified.p_positive === 'number' && (
              <div className="pt-1 font-mono text-[11px] text-sky-900/75">
                3-pass mean p_pos = {selectedPair.verdicts.llm_kg_verified.p_positive.toFixed(2)}
                {selectedPair.verdicts.llm_kg_verified.p_positive_passes &&
                  ` [${selectedPair.verdicts.llm_kg_verified.p_positive_passes.map((v) => v.toFixed(2)).join(', ')}]`}
              </div>
            )}
          </div>

          {/* Ground Truth */}
          <div className="rounded-xl border border-slate-200 bg-white p-4 flex flex-col justify-between space-y-3">
            <div>
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                Literature Ground Truth
              </span>
              <div className="mt-3">
                <StatusBadge label={selectedPair.ground_truth} size="md" />
              </div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs space-y-1">
              <div>
                <span className="font-semibold text-slate-700">LLM-Only Correct: </span>
                <span className="font-mono font-bold">
                  {selectedPair.verdicts.llm_only.label === selectedPair.ground_truth ? 'YES' : 'NO'}
                </span>
              </div>
              <div>
                <span className="font-semibold text-slate-700">LLM + KG Correct: </span>
                <span className="font-mono font-bold">
                  {selectedPair.verdicts.llm_kg_verified.label === selectedPair.ground_truth ? 'YES' : 'NO'}
                </span>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
