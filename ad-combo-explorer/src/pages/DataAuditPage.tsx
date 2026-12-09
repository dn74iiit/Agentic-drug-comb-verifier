import { useMemo, useState } from 'react';
import { ExternalLink, Filter, Search } from 'lucide-react';
import { CodeEvidenceCard } from '../components/CodeEvidenceCard';
import { StatusBadge } from '../components/StatusBadge';
import type { AuditDatasetRow, AuditStatus } from '../types/schema';

interface DataAuditPageProps {
  auditDataset: AuditDatasetRow[];
}

const AUDIT_STATUS_ORDER: AuditStatus[] = [
  'Kept',
  'Non-Drug/Toxin',
  'Duplicate',
  'Non-AD',
  'Label Conflict',
  'Retracted',
];

const PAGE_SIZE = 25;

export function DataAuditPage({ auditDataset }: DataAuditPageProps) {
  const [selectedStatus, setSelectedStatus] = useState<AuditStatus | 'All'>('All');
  const [primekgFilter, setPrimekgFilter] = useState<'All' | 'Mapped' | 'Unmapped'>('All');
  const [searchQuery, setSearchQuery] = useState('');
  const [page, setPage] = useState(1);

  const statusCounts = useMemo(() => {
    const counts: Record<AuditStatus, number> = {
      Kept: 0,
      'Non-AD': 0,
      Retracted: 0,
      'Non-Drug/Toxin': 0,
      Duplicate: 0,
      'Label Conflict': 0,
    };
    for (const row of auditDataset) {
      counts[row.audit_status] = (counts[row.audit_status] ?? 0) + 1;
    }
    return counts;
  }, [auditDataset]);

  const filteredRows = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return auditDataset.filter((row) => {
      if (selectedStatus !== 'All' && row.audit_status !== selectedStatus) return false;
      if (primekgFilter === 'Mapped' && !row.mapped_in_primekg) return false;
      if (primekgFilter === 'Unmapped' && row.mapped_in_primekg) return false;
      if (q) {
        const hay = `${row.row_id} ${row.drug_a} ${row.drug_b} ${row.pmid} ${row.reviewer_note}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [auditDataset, selectedStatus, primekgFilter, searchQuery]);

  const totalPages = Math.max(1, Math.ceil(filteredRows.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const pageRows = filteredRows.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE);

  function handleStatusToggle(status: AuditStatus | 'All') {
    setSelectedStatus((prev) => (prev === status && status !== 'All' ? 'All' : status));
    setPage(1);
  }

  return (
    <div className="space-y-6">
      {/* Audit Breakdown Strip */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              Coated-LLM 280-Row Adversarial Audit Breakdown
            </h2>
            <p className="text-sm text-slate-600">
              Click any status badge to filter the audited dataset below ({auditDataset.length} total rows).
            </p>
          </div>
          <button
            type="button"
            onClick={() => handleStatusToggle('All')}
            className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition-colors ${
              selectedStatus === 'All'
                ? 'border-slate-900 bg-slate-900 text-white'
                : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
            }`}
          >
            All Rows ({auditDataset.length})
          </button>
        </div>

        <div className="mt-4 flex flex-wrap gap-2.5">
          {AUDIT_STATUS_ORDER.map((status) => {
            const count = statusCounts[status];
            const isSelected = selectedStatus === status;
            return (
              <button
                key={status}
                type="button"
                onClick={() => handleStatusToggle(status)}
                className={`inline-flex items-center gap-2 rounded-xl border px-3 py-2 text-sm transition-all ${
                  isSelected
                    ? 'border-slate-900 bg-slate-100 ring-2 ring-slate-900/15'
                    : 'border-slate-200 bg-slate-50 hover:bg-slate-100'
                }`}
              >
                <StatusBadge label={status} size="sm" />
                <span className="font-mono font-bold text-slate-900">{count}</span>
              </button>
            );
          })}
        </div>
      </section>

      {/* Three Hard-Evidence Proof Cards */}
      <section aria-label="Hard Evidence Audit Proofs" className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <CodeEvidenceCard
          badge="Retracted Study"
          badgeVariant="rose"
          title="Retracted Paper Included in Coated-LLM"
          sourceLabel="PMID 36078067 · row_idx=257"
          summary="Urolithin A + Green Tea Extract (EGCG) carries live NCBI PublicationType 'Retracted Publication' yet appears as a Positive training/eval example."
          metaRows={[
            { label: 'CSV Title', value: 'RETRACTED: A Combination Therapy of Urolithin A+EGCG...' },
            { label: 'PubMed Type', value: "['Journal Article', ..., 'Retracted Publication']" },
            { label: 'Model / Label', value: 'hAbKI Mice · Positive (2022)' },
          ]}
          externalUrl="https://pubmed.ncbi.nlm.nih.gov/36078067/"
          externalLabel="Verify Retraction on PubMed (PMID 36078067)"
        />

        <CodeEvidenceCard
          badge="PrimeKG Graph Bug"
          badgeVariant="amber"
          title="All 2.67M DrugBank DDIs Labeled 'synergistic'"
          sourceLabel="PrimeKG/knowledge_graph/build_graph.ipynb:L832"
          summary="PrimeKG scrapes every DrugBank <drug-interaction> tag (including adverse/antagonistic DDIs) and hardcodes display_relation = 'synergistic interaction'."
          lines={[
            { lineNumber: 829, text: "df_drug_drug['y_type'] = 'drug'" },
            { lineNumber: 830, text: "df_drug_drug['y_source'] = 'DrugBank'" },
            { lineNumber: 831, text: "df_drug_drug['relation'] = 'drug_drug'" },
            { lineNumber: 832, text: "df_drug_drug['display_relation'] = 'synergistic interaction'", highlight: true },
            { lineNumber: 833, text: 'df_drug_drug = clean_edges(df_drug_drug)' },
          ]}
        />

        <CodeEvidenceCard
          badge="Coated-LLM Baseline Bug"
          badgeVariant="blue"
          title="0.52 Baseline Uses Naive Set Overlap Only"
          sourceLabel="Coated-LLM/baseline model/baseline_functions.py:L59-77"
          summary="Coated-LLM's baseline checks only whether drug target sets hitting Agora genes are disjoint—zero PPI shortest paths, proximity z-scores, or null calibration."
          lines={[
            { lineNumber: 63, text: 'if len_overlapA == 0 or len_overlapB == 0:' },
            { lineNumber: 64, text: '    is_overlap = True' },
            { lineNumber: 65, text: 'else:' },
            { lineNumber: 66, text: '    is_overlap = not overlapA_genes.isdisjoint(overlapB_genes)', highlight: true },
            { lineNumber: 73, text: 'elif is_overlap:' },
            { lineNumber: 74, text: "    efficacy = 'Non-positive'", highlight: true },
            { lineNumber: 75, text: 'else:' },
            { lineNumber: 76, text: "    efficacy = 'Positive'", highlight: true },
          ]}
        />
      </section>

      {/* Searchable / Filterable Audit Table */}
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
          <div className="relative flex-1 max-w-md">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                setPage(1);
              }}
              placeholder="Search drug name, PMID, or reviewer note..."
              className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/20"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1 text-xs font-medium text-slate-500">
              <Filter className="h-3.5 w-3.5" />
              Filters:
            </span>
            <select
              aria-label="Filter by audit status"
              value={selectedStatus}
              onChange={(e) => handleStatusToggle(e.target.value as AuditStatus | 'All')}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-800 focus:border-sky-500 focus:outline-none"
            >
              <option value="All">All Statuses</option>
              {AUDIT_STATUS_ORDER.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>

            <select
              aria-label="Filter by PrimeKG mapping"
              value={primekgFilter}
              onChange={(e) => {
                setPrimekgFilter(e.target.value as 'All' | 'Mapped' | 'Unmapped');
                setPage(1);
              }}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-800 focus:border-sky-500 focus:outline-none"
            >
              <option value="All">PrimeKG: All</option>
              <option value="Mapped">Both Mapped in PrimeKG</option>
              <option value="Unmapped">Unmapped / Partial</option>
            </select>
          </div>
        </div>

        <div className="mt-4 flex items-center justify-between text-xs text-slate-500">
          <span>
            Showing <strong className="font-mono text-slate-800">{pageRows.length}</strong> of{' '}
            <strong className="font-mono text-slate-800">{filteredRows.length}</strong> matching rows
          </span>
          <span>
            Page <span className="font-mono">{safePage}</span> / <span className="font-mono">{totalPages}</span>
          </span>
        </div>

        <div className="mt-2 overflow-x-auto rounded-lg border border-slate-200">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs uppercase tracking-wider text-slate-600 border-b border-slate-200">
              <tr>
                <th className="px-3 py-2.5 font-semibold">Row</th>
                <th className="px-3 py-2.5 font-semibold">Drug A</th>
                <th className="px-3 py-2.5 font-semibold">Drug B</th>
                <th className="px-3 py-2.5 font-semibold">Label</th>
                <th className="px-3 py-2.5 font-semibold">PMID</th>
                <th className="px-3 py-2.5 font-semibold">Audit Status</th>
                <th className="px-3 py-2.5 font-semibold">PrimeKG</th>
                <th className="px-3 py-2.5 font-semibold">Reviewer Note</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {pageRows.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-8 text-center text-sm text-slate-500">
                    No audit rows match the current filter criteria.
                  </td>
                </tr>
              ) : (
                pageRows.map((row) => (
                  <tr key={row.row_id} className="hover:bg-slate-50/70 align-top">
                    <td className="px-3 py-2.5 font-mono text-xs text-slate-500">{row.row_id}</td>
                    <td className="px-3 py-2.5 font-medium text-slate-900 max-w-[200px] break-words">
                      {row.drug_a}
                    </td>
                    <td className="px-3 py-2.5 font-medium text-slate-900 max-w-[200px] break-words">
                      {row.drug_b}
                    </td>
                    <td className="px-3 py-2.5">
                      <StatusBadge label={row.original_label} size="sm" />
                    </td>
                    <td className="px-3 py-2.5 font-mono text-xs whitespace-nowrap">
                      {row.pmid ? (
                        <a
                          href={`https://pubmed.ncbi.nlm.nih.gov/${row.pmid}/`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 text-sky-700 hover:text-sky-900 hover:underline"
                        >
                          <span>{row.pmid}</span>
                          <ExternalLink className="h-3 w-3" />
                        </a>
                      ) : (
                        <span className="text-slate-400">N/A</span>
                      )}
                    </td>
                    <td className="px-3 py-2.5">
                      <StatusBadge label={row.audit_status} size="sm" />
                    </td>
                    <td className="px-3 py-2.5">
                      <span
                        className={`inline-flex rounded px-2 py-0.5 font-mono text-xs font-medium ${
                          row.mapped_in_primekg
                            ? 'bg-emerald-50 text-emerald-800 border border-emerald-200'
                            : 'bg-slate-100 text-slate-600 border border-slate-200'
                        }`}
                      >
                        {row.mapped_in_primekg ? 'Mapped' : 'No'}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-xs text-slate-600 min-w-[240px] max-w-md">
                      {row.reviewer_note}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        {totalPages > 1 && (
          <div className="mt-4 flex items-center justify-between">
            <button
              type="button"
              disabled={safePage <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40"
            >
              Previous
            </button>
            <div className="flex items-center gap-1 text-xs font-mono text-slate-600">
              Page {safePage} of {totalPages}
            </div>
            <button
              type="button"
              disabled={safePage >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40"
            >
              Next
            </button>
          </div>
        )}
      </section>
    </div>
  );
}
