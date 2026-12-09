import { useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { AlertTriangle, FlaskConical } from 'lucide-react';

interface ArmStat {
  auroc_mean: number;
  auroc_ci95: [number, number];
  mcc_mean: number;
  null_auroc_mean: number;
  p_vs_null: number;
  p_below_null: number;
}
interface FeatureTest {
  raw_auroc: number;
  p_two_sided: number;
}
interface RunBlock {
  n: number;
  pos: number;
  neg: number;
  arms: Record<string, ArmStat>;
  feature_tests: Record<string, FeatureTest>;
}
interface RobustnessData {
  tiers: Array<{ tier: string; n: number; pos: number; neg: number }>;
  original_judge: RunBlock;
  judge_v1_1: RunBlock;
}

const FEATURE_LABELS: Record<string, string> = {
  proximity_z_a: 'Proximity z (drug A)',
  proximity_z_b: 'Proximity z (drug B)',
  separation_sab: 'Separation s_AB',
  verified_ratio: 'Verified-claim ratio',
  judge_prob_with_kg: 'Judge probability (with KG)',
  llm_only_prob: 'LLM-only probability',
};

function ArmTable({ title, block }: { title: string; block: RunBlock }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full text-left text-xs sm:text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-slate-500">
              <th className="py-1.5 pr-3 font-medium">Arm</th>
              <th className="py-1.5 pr-3 font-medium">AUROC (95% CI)</th>
              <th className="py-1.5 font-medium">MCC</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(block.arms).map(([name, a]) => (
              <tr key={name} className="border-b border-slate-100 last:border-0">
                <td className="py-1.5 pr-3 text-slate-800">{name}</td>
                <td className="py-1.5 pr-3 font-mono">
                  {a.auroc_mean.toFixed(2)}{' '}
                  <span className="text-slate-500">
                    ({a.auroc_ci95[0].toFixed(2)}–{a.auroc_ci95[1].toFixed(2)})
                  </span>
                </td>
                <td className="py-1.5 font-mono">{a.mcc_mean.toFixed(2)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function RobustnessPage() {
  const [data, setData] = useState<RobustnessData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetch(`${import.meta.env.BASE_URL}data/robustness.json`, { cache: 'no-store' })
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json() as Promise<RobustnessData>;
      })
      .then((d) => !cancelled && setData(d))
      .catch((e: unknown) => !cancelled && setError(e instanceof Error ? e.message : 'Load failed'));
    return () => {
      cancelled = true;
    };
  }, []);

  if (error) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
        Could not load robustness.json ({error}). Run <code>python export_robustness.py</code>.
      </div>
    );
  }
  if (!data) return <div className="text-sm text-slate-500">Loading robustness analysis…</div>;

  const features = Object.entries(data.judge_v1_1.feature_tests);

  return (
    <div className="space-y-6">
      <div className="flex items-start gap-3 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950">
        <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-700" />
        <p>
          <strong>Low-powered result.</strong> The evaluated set has {data.judge_v1_1.pos} positive and only{' '}
          {data.judge_v1_1.neg} negative pairs. No arm is distinguishable from chance, and an AUROC below 0.5 from
          cross-validation is expected when a feature carries no signal, not evidence of an inverted effect.
        </p>
      </div>

      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <h2 className="text-base font-semibold text-slate-900">Where the 280 pairs go</h2>
        <p className="mt-1 text-xs text-slate-500">
          PrimeKG coverage, not the audit, limits the evaluable set. Negatives drop from 30 to 7.
        </p>
        <div className="mt-3 h-64">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data.tiers} layout="vertical" margin={{ left: 24, right: 40 }}>
              <CartesianGrid strokeDasharray="3 3" horizontal={false} />
              <XAxis type="number" />
              <YAxis type="category" dataKey="tier" width={160} tick={{ fontSize: 12 }} />
              <Tooltip />
              <Bar dataKey="pos" stackId="a" name="Positive" fill="#0f766e" />
              <Bar dataKey="neg" stackId="a" name="Negative" fill="#be123c">
                <LabelList dataKey="n" position="right" />
                {data.tiers.map((t) => (
                  <Cell key={t.tier} fill="#be123c" />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>

      <div className="grid gap-4 lg:grid-cols-2">
        <ArmTable title="Original judge prompt (v1.0 verdicts)" block={data.original_judge} />
        <ArmTable title="Re-run with judge prompt v1.1" block={data.judge_v1_1} />
      </div>

      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <h2 className="flex items-center gap-2 text-base font-semibold text-slate-900">
          <FlaskConical className="h-4 w-4 text-slate-600" /> Model-free signal test (judge v1.1)
        </h2>
        <p className="mt-1 text-xs text-slate-500">
          Each feature's own AUROC against the labels, with a two-sided permutation p-value. This is the primary
          signal test.
        </p>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-xs sm:text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-slate-500">
                <th className="py-1.5 pr-3 font-medium">Feature</th>
                <th className="py-1.5 pr-3 font-medium">AUROC</th>
                <th className="py-1.5 font-medium">Two-sided p</th>
              </tr>
            </thead>
            <tbody>
              {features.map(([k, t]) => (
                <tr key={k} className="border-b border-slate-100 last:border-0">
                  <td className="py-1.5 pr-3 text-slate-800">{FEATURE_LABELS[k] ?? k}</td>
                  <td className="py-1.5 pr-3 font-mono">{t.raw_auroc.toFixed(2)}</td>
                  <td className={`py-1.5 font-mono ${t.p_two_sided < 0.05 ? 'font-bold text-emerald-700' : 'text-slate-600'}`}>
                    {t.p_two_sided.toFixed(2)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
