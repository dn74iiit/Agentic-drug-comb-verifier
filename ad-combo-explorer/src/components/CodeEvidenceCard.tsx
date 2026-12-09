import { ExternalLink, FileCode2, FileWarning } from 'lucide-react';
import { StatusBadge } from './StatusBadge';

export interface CodeLine {
  lineNumber: number;
  text: string;
  highlight?: boolean;
}

export interface CodeEvidenceCardProps {
  badge: string;
  badgeVariant: 'rose' | 'amber' | 'blue';
  title: string;
  sourceLabel: string;
  summary: string;
  lines?: CodeLine[];
  externalUrl?: string;
  externalLabel?: string;
  metaRows?: Array<{ label: string; value: string }>;
}

export function CodeEvidenceCard({
  badge,
  badgeVariant,
  title,
  sourceLabel,
  summary,
  lines,
  externalUrl,
  externalLabel,
  metaRows,
}: CodeEvidenceCardProps) {
  return (
    <article className="flex flex-col rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <StatusBadge label={badge} variant={badgeVariant} />
        <span className="inline-flex items-center gap-1.5 rounded-md bg-slate-100 px-2.5 py-1 font-mono text-xs text-slate-700">
          {lines ? <FileCode2 className="h-3.5 w-3.5 text-slate-500" /> : <FileWarning className="h-3.5 w-3.5 text-rose-600" />}
          {sourceLabel}
        </span>
      </div>

      <h3 className="mt-3 text-base font-semibold text-slate-900">{title}</h3>
      <p className="mt-1.5 text-sm text-slate-600 leading-relaxed">{summary}</p>

      {metaRows && metaRows.length > 0 && (
        <dl className="mt-3 space-y-1.5 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
          {metaRows.map((row) => (
            <div key={row.label} className="flex flex-col sm:flex-row sm:gap-2">
              <dt className="font-semibold text-slate-700 shrink-0">{row.label}:</dt>
              <dd className="font-mono text-slate-800 break-words">{row.value}</dd>
            </div>
          ))}
        </dl>
      )}

      {lines && lines.length > 0 && (
        <div className="mt-3 overflow-x-auto rounded-lg border border-slate-200 bg-slate-900 p-3 text-xs font-mono text-slate-100">
          <pre className="space-y-0.5">
            {lines.map((line) => (
              <div
                key={line.lineNumber}
                className={`flex gap-3 px-2 py-0.5 rounded ${
                  line.highlight ? 'bg-rose-500/25 text-rose-100 font-semibold' : ''
                }`}
              >
                <span className="select-none text-slate-400 w-7 text-right shrink-0">
                  {line.lineNumber}
                </span>
                <span className="whitespace-pre">{line.text}</span>
              </div>
            ))}
          </pre>
        </div>
      )}

      {externalUrl && (
        <div className="mt-auto pt-3">
          <a
            href={externalUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 text-sm font-medium text-sky-700 hover:text-sky-900 hover:underline"
          >
            <span>{externalLabel ?? externalUrl}</span>
            <ExternalLink className="h-4 w-4" />
          </a>
        </div>
      )}
    </article>
  );
}
