import { useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from 'recharts';
import { Award, BrainCircuit, Database, ShieldAlert } from 'lucide-react';
import type { NullDistributionData, NullDistributionPoint, SummaryMetrics } from '../types/schema';

interface OverviewPageProps {
  summaryMetrics: SummaryMetrics;
  nullDistribution: NullDistributionData;
}

interface ScatterPlotPoint extends NullDistributionPoint {
  xPlot: number;
}

function formatCompactMillions(n: number): string {
  if (n >= 1_000_000) {
    return `${(n / 1_000_000).toFixed(2)}M`;
  }
  return n.toLocaleString();
}

export function OverviewPage({ summaryMetrics, nullDistribution }: OverviewPageProps) {
  const { dataset_stats: stats, arms: defaultArms, arms_tier1, arms_tier2 } = summaryMetrics;
  const hasTierToggle = Boolean(arms_tier1?.length && arms_tier2?.length);
  const [selectedTier, setSelectedTier] = useState<'tier2' | 'tier1'>('tier2');
  const arms =
    hasTierToggle && selectedTier === 'tier1'
      ? (arms_tier1 ?? defaultArms)
      : (arms_tier2 ?? defaultArms);
  const cleanRows = stats.raw_rows - stats.corrupted_rows_removed;

  const bestArm = arms.reduce(
    (best, cur) => (cur.mcc > best.mcc ? cur : best),
    arms[0]
  );

  // Add slight deterministic x-jitter solely to prevent identical path lengths stacking completely on top of one another
  const scatterPositive: ScatterPlotPoint[] = [];
  const scatterNegative: ScatterPlotPoint[] = [];

  nullDistribution.pairs.forEach((pt, idx) => {
    const jitter = ((idx % 5) - 2) * 0.045;
    const item: ScatterPlotPoint = {
      ...pt,
      xPlot: Number((pt.raw_shortest_path + jitter).toFixed(3)),
    };
    if (pt.ground_truth === 'Positive') {
      scatterPositive.push(item);
    } else {
      scatterNegative.push(item);
    }
  });

  const posSigCount = scatterPositive.filter(
    (p) => p.proximity_z < nullDistribution.significance_threshold_z
  ).length;
  const negSigCount = scatterNegative.filter(
    (p) => p.proximity_z < nullDistribution.significance_threshold_z
  ).length;

  return (
    <div className="space-y-6">
      {/* KPI Row */}
      <section aria-label="Project Key Performance Indicators" className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Audit-Clean vs. Raw Rows
            </span>
            <Database className="h-5 w-5 text-sky-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="font-mono text-3xl font-bold text-slate-900">
              {cleanRows}
            </span>
            <span className="font-mono text-sm text-slate-500">
              / {stats.raw_rows} raw
            </span>
          </div>
          <p className="mt-2 text-xs text-slate-600">
            <span className="font-mono font-semibold text-rose-700">{stats.corrupted_rows_removed}</span>{' '}
            excluded by audit (toxins, non-drugs, bundles, duplicates) ·{' '}
            <span className="font-mono font-semibold text-emerald-700">
              {stats.clean_primekg_mapped_pairs}
            </span>{' '}
            Tier 1 lit pairs ·{' '}
            <span className="font-mono font-semibold text-sky-700">
              {stats.tier2_balanced_pairs ?? stats.clean_primekg_mapped_pairs}
            </span>{' '}
            Tier 2 balanced (1:1)
          </p>
        </div>

        <div className="rounded-xl border border-amber-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              PrimeKG Mislabeled DDI Edges
            </span>
            <ShieldAlert className="h-5 w-5 text-amber-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="font-mono text-3xl font-bold text-amber-900">
              {formatCompactMillions(stats.primekg_mislabeled_ddi_edges)}
            </span>
            <span className="font-mono text-xs text-slate-500">
              ({stats.primekg_mislabeled_ddi_edges.toLocaleString()})
            </span>
          </div>
          <p className="mt-2 text-xs text-slate-600">
            100% of DrugBank <code className="font-mono text-amber-900">drug_drug</code> edges hardcoded as{' '}
            <code className="font-mono">'synergistic interaction'</code> — stripped from verifier.
          </p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              LLM Memorization Probe Rate
            </span>
            <BrainCircuit className="h-5 w-5 text-purple-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="font-mono text-3xl font-bold text-slate-900">
              {(stats.memorization_probe_rate * 100).toFixed(0)}%
            </span>
            <span className="text-xs text-slate-500">recalled without RAG</span>
          </div>
          <p className="mt-2 text-xs text-slate-600">
            Source paper titles/findings recalled from pre-training weights, inflating LLM-only scores.
          </p>
        </div>

        <div className="rounded-xl border border-emerald-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Best Arm MCC &amp; Bal. Acc
            </span>
            <Award className="h-5 w-5 text-emerald-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-3">
            <span className="font-mono text-3xl font-bold text-emerald-800">
              {bestArm ? bestArm.mcc.toFixed(2) : '—'}
            </span>
            <span className="font-mono text-sm font-semibold text-slate-700">
              MCC · {bestArm ? `${(bestArm.balanced_acc * 100).toFixed(1)}%` : '—'} Bal Acc
            </span>
          </div>
          <p className="mt-2 text-xs text-slate-600">
            Top arm: <span className="font-semibold text-slate-900">{bestArm?.arm ?? 'N/A'}</span>
          </p>
        </div>
      </section>

      {/* Main Charts Grid */}
      <section className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* 4-Arm Benchmark Chart */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm lg:col-span-7">
          <div className="mb-4 flex flex-wrap items-start justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                4-Arm Benchmark Comparison
              </h2>
              <p className="text-sm text-slate-600">
                Imbalance-robust evaluation comparing Naive Overlap, KG-Only, LLM-Only, and LLM + KG + PubMed RAG.
              </p>
            </div>
            {hasTierToggle && (
              <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs font-medium">
                <button
                  type="button"
                  onClick={() => setSelectedTier('tier2')}
                  className={`rounded-md px-2.5 py-1 transition-colors ${
                    selectedTier === 'tier2'
                      ? 'bg-slate-900 text-white'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  Tier 2 Balanced (n={stats.tier2_balanced_pairs ?? 86})
                </button>
                <button
                  type="button"
                  onClick={() => setSelectedTier('tier1')}
                  className={`rounded-md px-2.5 py-1 transition-colors ${
                    selectedTier === 'tier1'
                      ? 'bg-slate-900 text-white'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  Tier 1 Lit (n={stats.clean_primekg_mapped_pairs})
                </button>
              </div>
            )}
          </div>

          <div className="h-80 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={arms} margin={{ top: 10, right: 16, left: 0, bottom: 20 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis
                  dataKey="arm"
                  tick={{ fill: '#334155', fontSize: 12 }}
                  interval={0}
                  angle={-10}
                  textAnchor="end"
                  height={50}
                />
                <YAxis
                  domain={[0, 1]}
                  tick={{ fill: '#475569', fontSize: 12 }}
                  tickFormatter={(v: number) => v.toFixed(1)}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#ffffff',
                    borderColor: '#cbd5e1',
                    borderRadius: '0.5rem',
                    fontSize: '13px',
                  }}
                  formatter={(value: number, name: string) => [value.toFixed(2), name]}
                />
                <Legend wrapperStyle={{ fontSize: '12px', paddingTop: '8px' }} />
                <Bar dataKey="balanced_acc" name="Balanced Acc" fill="#0284c7" radius={[4, 4, 0, 0]} />
                <Bar dataKey="mcc" name="MCC" fill="#059669" radius={[4, 4, 0, 0]} />
                <Bar dataKey="auroc" name="AUROC" fill="#7c3aed" radius={[4, 4, 0, 0]} />
                <Bar dataKey="auprc" name="AUPRC" fill="#d97706" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>

          {/* Exact numeric reference table */}
          <div className="mt-4 overflow-x-auto border-t border-slate-100 pt-3">
            <table className="w-full text-left text-xs sm:text-sm">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-2 pr-3 font-semibold">Evaluation Arm</th>
                  <th className="py-2 px-3 font-semibold text-right">Bal. Acc</th>
                  <th className="py-2 px-3 font-semibold text-right">MCC</th>
                  <th className="py-2 px-3 font-semibold text-right">AUROC</th>
                  <th className="py-2 pl-3 font-semibold text-right">AUPRC</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {arms.map((arm) => {
                  const isBest = arm.arm === bestArm?.arm;
                  return (
                    <tr key={arm.arm} className={isBest ? 'bg-emerald-50/50 font-semibold' : ''}>
                      <td className="py-2 pr-3 text-slate-900">{arm.arm}</td>
                      <td className="py-2 px-3 text-right font-mono text-slate-800">{arm.balanced_acc.toFixed(2)}</td>
                      <td className="py-2 px-3 text-right font-mono text-emerald-800">{arm.mcc.toFixed(2)}</td>
                      <td className="py-2 px-3 text-right font-mono text-slate-800">{arm.auroc.toFixed(2)}</td>
                      <td className="py-2 pl-3 text-right font-mono text-slate-800">{arm.auprc.toFixed(2)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>

        {/* Null-Model Comparison Plot */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm lg:col-span-5 flex flex-col">
          <div className="mb-3">
            <h2 className="text-base font-semibold text-slate-900">
              Raw Path Length vs. Degree-Matched Null z-Score
            </h2>
            <p className="text-sm text-slate-600">
              Pairs with identical shortest paths (length 2–3) separate only after degree-preserving null normalization (
              <span className="font-mono font-semibold text-emerald-800">
                z &lt; {nullDistribution.significance_threshold_z}
              </span>
              ).
            </p>
          </div>

          <div className="h-80 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ top: 16, right: 18, left: 0, bottom: 20 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis
                  type="number"
                  dataKey="xPlot"
                  name="Shortest Path"
                  domain={[0.5, 4.5]}
                  ticks={[1, 2, 3, 4]}
                  tick={{ fill: '#334155', fontSize: 12 }}
                  label={{
                    value: 'Raw PrimeKG Shortest-Path Distance',
                    position: 'insideBottom',
                    offset: -10,
                    fontSize: 12,
                    fill: '#475569',
                  }}
                />
                <YAxis
                  type="number"
                  dataKey="proximity_z"
                  name="Null z-score"
                  domain={[-3.0, 1.5]}
                  tick={{ fill: '#334155', fontSize: 12 }}
                  label={{
                    value: 'Proximity z-score',
                    angle: -90,
                    position: 'insideLeft',
                    fontSize: 12,
                    fill: '#475569',
                  }}
                />
                <ZAxis range={[65, 65]} />
                <Tooltip
                  cursor={{ strokeDasharray: '3 3' }}
                  content={({ active, payload }) => {
                    if (!active || !payload || !payload.length) return null;
                    const pt = payload[0].payload as ScatterPlotPoint;
                    return (
                      <div className="rounded-lg border border-slate-300 bg-white p-3 text-xs shadow-md">
                        <div className="font-semibold text-slate-900">{pt.label}</div>
                        <div className="mt-1 space-y-0.5 font-mono text-slate-700">
                          <div>Ground Truth: {pt.ground_truth}</div>
                          <div>Raw Shortest Path: {pt.raw_shortest_path}</div>
                          <div>Proximity z: {pt.proximity_z.toFixed(2)}</div>
                          <div>Separation s_AB: {pt.separation_sab.toFixed(2)}</div>
                        </div>
                      </div>
                    );
                  }}
                />
                <Legend wrapperStyle={{ fontSize: '12px', paddingTop: '6px' }} />
                <ReferenceLine
                  y={nullDistribution.significance_threshold_z}
                  stroke="#e11d48"
                  strokeDasharray="6 4"
                  strokeWidth={2}
                  label={{
                    value: `z = ${nullDistribution.significance_threshold_z} (sig.)`,
                    position: 'insideTopRight',
                    fill: '#be123c',
                    fontSize: 11,
                    fontWeight: 600,
                  }}
                />
                <Scatter
                  name="Positive Pairs"
                  data={scatterPositive}
                  fill="#059669"
                />
                <Scatter
                  name="Negative Pairs"
                  data={scatterNegative}
                  fill="#e11d48"
                />
              </ScatterChart>
            </ResponsiveContainer>
          </div>

          <div className="mt-auto grid grid-cols-2 gap-3 border-t border-slate-100 pt-3 text-xs">
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3">
              <div className="font-semibold text-emerald-900">
                Positive Significant (z &lt; {nullDistribution.significance_threshold_z})
              </div>
              <div className="mt-1 font-mono text-lg font-bold text-emerald-800">
                {posSigCount} / {scatterPositive.length}
              </div>
            </div>
            <div className="rounded-lg border border-rose-200 bg-rose-50 p-3">
              <div className="font-semibold text-rose-900">
                Negative Significant (z &lt; {nullDistribution.significance_threshold_z})
              </div>
              <div className="mt-1 font-mono text-lg font-bold text-rose-800">
                {negSigCount} / {scatterNegative.length}
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
