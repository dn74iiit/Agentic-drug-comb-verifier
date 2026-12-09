import { useEffect, useMemo, useState } from 'react';
import {
  CheckCircle2,
  ClipboardEdit,
  Download,
  ExternalLink,
  RotateCcw,
} from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import type {
  FailureCategory,
  HumanClaimAuditRow,
  HumanStatus,
  KgStatus,
} from '../types/schema';

interface HumanAuditPageProps {
  initialClaims: HumanClaimAuditRow[];
}

const STORAGE_KEY = 'ad_combo_human_claim_audit_v1';

const KG_ROWS: KgStatus[] = ['Supported', 'Contradicted', 'Unverifiable'];
const HUMAN_COLS: Exclude<HumanStatus, 'Pending'>[] = ['True', 'False', 'Unclear'];
const FAILURE_CATEGORIES: FailureCategory[] = [
  'None',
  'Hallucination Caught by KG',
  'KG-True but Failed In Vivo',
  'KG Incomplete',
];

const EXPECTED_AGREEMENT: Record<KgStatus, Exclude<HumanStatus, 'Pending'>> = {
  Supported: 'True',
  Contradicted: 'False',
  Unverifiable: 'Unclear',
};

export function HumanAuditPage({ initialClaims }: HumanAuditPageProps) {
  const [claims, setClaims] = useState<HumanClaimAuditRow[]>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (Array.isArray(parsed) && parsed.length > 0) {
          return parsed as HumanClaimAuditRow[];
        }
      }
    } catch {
      // Ignore invalid draft cache
    }
    return initialClaims;
  });

  const [gradingMode, setGradingMode] = useState<boolean>(false);
  const [reviewerName, setReviewerName] = useState<string>('Reviewer');
  const [statusFilter, setStatusFilter] = useState<'All' | 'Pending' | 'Graded'>('All');

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(claims));
    } catch {
      // Ignore storage quota errors
    }
  }, [claims]);

  const stats = useMemo(() => {
    const matrix: Record<KgStatus, Record<Exclude<HumanStatus, 'Pending'>, number>> = {
      Supported: { True: 0, False: 0, Unclear: 0 },
      Contradicted: { True: 0, False: 0, Unclear: 0 },
      Unverifiable: { True: 0, False: 0, Unclear: 0 },
    };

    const failureCounts: Record<FailureCategory, number> = {
      None: 0,
      'Hallucination Caught by KG': 0,
      'KG-True but Failed In Vivo': 0,
      'KG Incomplete': 0,
    };

    let gradedCount = 0;
    let pendingCount = 0;
    let agreedCount = 0;

    for (const c of claims) {
      failureCounts[c.failure_category] = (failureCounts[c.failure_category] ?? 0) + 1;
      if (c.human_status === 'Pending') {
        pendingCount += 1;
        continue;
      }
      gradedCount += 1;
      matrix[c.kg_status][c.human_status] += 1;
      if (EXPECTED_AGREEMENT[c.kg_status] === c.human_status) {
        agreedCount += 1;
      }
    }

    const agreementPct = gradedCount > 0 ? (agreedCount / gradedCount) * 100 : 0;

    return {
      matrix,
      failureCounts,
      gradedCount,
      pendingCount,
      agreedCount,
      agreementPct,
    };
  }, [claims]);

  const filteredClaims = useMemo(() => {
    if (statusFilter === 'Pending') return claims.filter((c) => c.human_status === 'Pending');
    if (statusFilter === 'Graded') return claims.filter((c) => c.human_status !== 'Pending');
    return claims;
  }, [claims, statusFilter]);

  function updateClaim(claimId: string, patch: Partial<HumanClaimAuditRow>) {
    setClaims((prev) =>
      prev.map((c) => (c.claim_id === claimId ? { ...c, ...patch } : c))
    );
  }

  function handleExportJson() {
    const blob = new Blob([JSON.stringify(claims, null, 2) + '\n'], {
      type: 'application/json',
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'human_claim_audit.json';
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  function handleReset() {
    localStorage.removeItem(STORAGE_KEY);
    setClaims(initialClaims);
  }

  return (
    <div className="space-y-6">
      {/* Agreement Summary */}
      <section className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* 3x3 Confusion Matrix */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm lg:col-span-7">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                KG Verifier vs. Human Faithfulness 3×3 Matrix
              </h2>
              <p className="text-xs text-slate-600 mt-0.5">
                Diagonal exact agreement: <span className="font-mono">Supported ↔ True</span>,{' '}
                <span className="font-mono">Contradicted ↔ False</span>,{' '}
                <span className="font-mono">Unverifiable ↔ Unclear</span>
              </p>
            </div>
            <div className="flex items-center gap-2">
              <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-right">
                <div className="text-[11px] font-semibold uppercase text-emerald-800">
                  Exact Agreement
                </div>
                <div className="font-mono text-lg font-bold text-emerald-900">
                  {stats.agreementPct.toFixed(1)}%{' '}
                  <span className="text-xs font-normal">
                    ({stats.agreedCount}/{stats.gradedCount})
                  </span>
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-slate-100 px-3 py-1.5 text-right">
                <div className="text-[11px] font-semibold uppercase text-slate-600">Pending</div>
                <div className="font-mono text-lg font-bold text-slate-900">
                  {stats.pendingCount}
                </div>
              </div>
            </div>
          </div>

          <div className="mt-4 overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr>
                  <th className="border border-slate-200 bg-slate-50 px-3 py-2 text-left text-xs font-semibold text-slate-600">
                    KG \ Human
                  </th>
                  {HUMAN_COLS.map((col) => (
                    <th
                      key={col}
                      className="border border-slate-200 bg-slate-50 px-3 py-2 text-center text-xs font-semibold text-slate-700"
                    >
                      {col}
                    </th>
                  ))}
                  <th className="border border-slate-200 bg-slate-50 px-3 py-2 text-center text-xs font-semibold text-slate-500">
                    Row Total
                  </th>
                </tr>
              </thead>
              <tbody>
                {KG_ROWS.map((row) => {
                  const rowTotal =
                    stats.matrix[row].True +
                    stats.matrix[row].False +
                    stats.matrix[row].Unclear;
                  return (
                    <tr key={row}>
                      <td className="border border-slate-200 bg-slate-50/70 px-3 py-2.5">
                        <StatusBadge label={row} size="sm" />
                      </td>
                      {HUMAN_COLS.map((col) => {
                        const val = stats.matrix[row][col];
                        const isDiag = EXPECTED_AGREEMENT[row] === col;
                        return (
                          <td
                            key={col}
                            className={`border border-slate-200 px-3 py-2.5 text-center font-mono text-base font-bold ${
                              isDiag
                                ? 'bg-emerald-50 text-emerald-900'
                                : val > 0
                                  ? 'bg-amber-50/70 text-amber-900'
                                  : 'bg-white text-slate-400'
                            }`}
                          >
                            {val}
                          </td>
                        );
                      })}
                      <td className="border border-slate-200 bg-slate-50/50 px-3 py-2.5 text-center font-mono text-sm font-semibold text-slate-700">
                        {rowTotal}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>

        {/* Failure Category Breakdown */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm lg:col-span-5 flex flex-col">
          <h2 className="text-base font-semibold text-slate-900">
            Failure Category Breakdown
          </h2>
          <p className="text-xs text-slate-600 mt-0.5">
            Live counts across all {claims.length} claims in the faithfulness audit.
          </p>

          <div className="mt-4 space-y-3 flex-1">
            {FAILURE_CATEGORIES.map((cat) => {
              const count = stats.failureCounts[cat];
              const pct = claims.length > 0 ? (count / claims.length) * 100 : 0;
              const barColor =
                cat === 'None'
                  ? 'bg-emerald-600'
                  : cat === 'Hallucination Caught by KG'
                    ? 'bg-sky-600'
                    : cat === 'KG-True but Failed In Vivo'
                      ? 'bg-rose-600'
                      : 'bg-amber-500';
              return (
                <div key={cat} className="space-y-1">
                  <div className="flex items-center justify-between text-xs sm:text-sm">
                    <span className="font-medium text-slate-800">{cat}</span>
                    <span className="font-mono font-semibold text-slate-900">
                      {count} ({pct.toFixed(0)}%)
                    </span>
                  </div>
                  <div className="h-2.5 w-full rounded-full bg-slate-100 overflow-hidden">
                    <div
                      className={`h-full rounded-full ${barColor}`}
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* Interactive Team Grading Toolbar */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => setGradingMode((m) => !m)}
              className={`inline-flex items-center gap-2 rounded-lg border px-4 py-2 text-sm font-semibold transition-colors ${
                gradingMode
                  ? 'border-sky-700 bg-sky-700 text-white shadow-sm'
                  : 'border-slate-300 bg-white text-slate-800 hover:bg-slate-50'
              }`}
            >
              <ClipboardEdit className="h-4 w-4" />
              <span>Team Grading Mode: {gradingMode ? 'ON' : 'OFF'}</span>
            </button>

            {gradingMode && (
              <div className="flex items-center gap-2">
                <label htmlFor="reviewer-name" className="text-xs font-semibold text-slate-600">
                  Reviewer:
                </label>
                <input
                  id="reviewer-name"
                  type="text"
                  value={reviewerName}
                  onChange={(e) => setReviewerName(e.target.value)}
                  className="w-36 rounded-lg border border-slate-300 px-2.5 py-1.5 text-sm text-slate-900 focus:border-sky-500 focus:outline-none"
                />
              </div>
            )}

            <div className="flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 p-1">
              {(['All', 'Pending', 'Graded'] as const).map((tab) => (
                <button
                  key={tab}
                  type="button"
                  onClick={() => setStatusFilter(tab)}
                  className={`rounded-md px-2.5 py-1 text-xs font-medium ${
                    statusFilter === tab
                      ? 'bg-white text-slate-900 shadow-sm'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  {tab}
                </button>
              ))}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleReset}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset Draft
            </button>

            <button
              type="button"
              onClick={handleExportJson}
              className="inline-flex items-center gap-2 rounded-lg bg-emerald-700 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-emerald-800"
            >
              <Download className="h-4 w-4" />
              <span>Export human_claim_audit.json</span>
            </button>
          </div>
        </div>

        {/* Claim Grading Table */}
        <div className="overflow-x-auto rounded-lg border border-slate-200">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs uppercase tracking-wider text-slate-600 border-b border-slate-200">
              <tr>
                <th className="px-3 py-2.5 font-semibold">Claim / Pair</th>
                <th className="px-3 py-2.5 font-semibold">Role</th>
                <th className="px-3 py-2.5 font-semibold">Triple</th>
                <th className="px-3 py-2.5 font-semibold">KG Status</th>
                <th className="px-3 py-2.5 font-semibold">Human Status</th>
                <th className="px-3 py-2.5 font-semibold">Failure Category</th>
                <th className="px-3 py-2.5 font-semibold">Evidence URL</th>
                <th className="px-3 py-2.5 font-semibold">Reviewer</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {filteredClaims.map((claim) => (
                <tr key={claim.claim_id} className="hover:bg-slate-50/70 align-top">
                  <td className="px-3 py-2.5 font-mono text-xs whitespace-nowrap">
                    <div className="font-bold text-slate-900">{claim.claim_id}</div>
                    <div className="text-slate-500">{claim.pair_id}</div>
                  </td>
                  <td className="px-3 py-2.5">
                    <span
                      className={`inline-flex rounded-md px-2 py-0.5 text-xs font-semibold ${
                        claim.agent_role === 'Advocate'
                          ? 'bg-sky-50 text-sky-800 border border-sky-200'
                          : 'bg-purple-50 text-purple-800 border border-purple-200'
                      }`}
                    >
                      {claim.agent_role}
                    </span>
                  </td>
                  <td className="px-3 py-2.5 font-mono text-xs text-slate-900 min-w-[220px]">
                    {claim.triple_text}
                  </td>
                  <td className="px-3 py-2.5">
                    <StatusBadge label={claim.kg_status} size="sm" />
                  </td>
                  <td className="px-3 py-2.5">
                    {gradingMode ? (
                      <div className="flex flex-wrap gap-1 min-w-[195px]">
                        {(['True', 'False', 'Unclear', 'Pending'] as HumanStatus[]).map(
                          (st) => {
                            const selected = claim.human_status === st;
                            return (
                              <button
                                key={st}
                                type="button"
                                onClick={() =>
                                  updateClaim(claim.claim_id, {
                                    human_status: st,
                                    reviewer_name:
                                      claim.reviewer_name || reviewerName.trim() || 'Reviewer',
                                  })
                                }
                                className={`rounded px-2 py-1 text-xs font-semibold border transition-colors ${
                                  selected
                                    ? st === 'True'
                                      ? 'border-emerald-700 bg-emerald-700 text-white'
                                      : st === 'False'
                                        ? 'border-rose-700 bg-rose-700 text-white'
                                        : st === 'Unclear'
                                          ? 'border-amber-600 bg-amber-600 text-white'
                                          : 'border-slate-700 bg-slate-700 text-white'
                                    : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-100'
                                }`}
                              >
                                {st}
                              </button>
                            );
                          }
                        )}
                      </div>
                    ) : (
                      <StatusBadge label={claim.human_status} size="sm" />
                    )}
                  </td>
                  <td className="px-3 py-2.5">
                    {gradingMode ? (
                      <select
                        aria-label={`Failure category for ${claim.claim_id}`}
                        value={claim.failure_category}
                        onChange={(e) =>
                          updateClaim(claim.claim_id, {
                            failure_category: e.target.value as FailureCategory,
                          })
                        }
                        className="rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800 focus:border-sky-500 focus:outline-none"
                      >
                        {FAILURE_CATEGORIES.map((cat) => (
                          <option key={cat} value={cat}>
                            {cat}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <span className="text-xs text-slate-700">{claim.failure_category}</span>
                    )}
                  </td>
                  <td className="px-3 py-2.5 min-w-[210px]">
                    {gradingMode ? (
                      <div className="flex items-center gap-1.5">
                        <input
                          type="url"
                          value={claim.evidence_url}
                          onChange={(e) =>
                            updateClaim(claim.claim_id, { evidence_url: e.target.value })
                          }
                          placeholder="https://pubmed.ncbi.nlm.nih.gov/..."
                          className="w-full rounded border border-slate-300 px-2 py-1 font-mono text-xs text-slate-800 focus:border-sky-500 focus:outline-none"
                        />
                        {claim.evidence_url.startsWith('http') && (
                          <a
                            href={claim.evidence_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            title="Open evidence URL"
                            className="text-sky-700 hover:text-sky-900 shrink-0"
                          >
                            <ExternalLink className="h-3.5 w-3.5" />
                          </a>
                        )}
                      </div>
                    ) : claim.evidence_url ? (
                      <a
                        href={claim.evidence_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 font-mono text-xs text-sky-700 hover:underline max-w-[200px] truncate"
                      >
                        <span className="truncate">{claim.evidence_url}</span>
                        <ExternalLink className="h-3 w-3 shrink-0" />
                      </a>
                    ) : (
                      <span className="text-xs text-slate-400">—</span>
                    )}
                  </td>
                  <td className="px-3 py-2.5 text-xs text-slate-600 whitespace-nowrap">
                    {claim.reviewer_name ? (
                      <span className="inline-flex items-center gap-1">
                        <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                        {claim.reviewer_name}
                      </span>
                    ) : (
                      <span className="text-slate-400">Unassigned</span>
                    )}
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
