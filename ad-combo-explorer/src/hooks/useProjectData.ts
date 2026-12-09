import { useCallback, useEffect, useState } from 'react';
import type {
  AuditDatasetRow,
  HumanClaimAuditRow,
  NullDistributionData,
  PairEvaluation,
  ProjectDataBundle,
  SummaryMetrics,
} from '../types/schema';

interface UseProjectDataState {
  data: ProjectDataBundle | null;
  loading: boolean;
  error: string | null;
  isMock: boolean;
  reload: () => void;
}

function unwrapArray<T>(raw: unknown): T[] {
  if (Array.isArray(raw)) {
    return raw as T[];
  }
  if (raw && typeof raw === 'object') {
    const obj = raw as Record<string, unknown>;
    if (Array.isArray(obj.data)) return obj.data as T[];
    if (Array.isArray(obj.items)) return obj.items as T[];
    if (Array.isArray(obj.rows)) return obj.rows as T[];
  }
  throw new Error('Expected JSON array payload.');
}

async function fetchJson<T>(url: string): Promise<T> {
  const res = await fetch(url, { cache: 'no-store' });
  if (!res.ok) {
    throw new Error(`Failed to fetch ${url} (HTTP ${res.status})`);
  }
  return (await res.json()) as T;
}

export function useProjectData(): UseProjectDataState {
  const [data, setData] = useState<ProjectDataBundle | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState<number>(0);

  const reload = useCallback(() => {
    setReloadTick((t) => t + 1);
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function loadAll() {
      setLoading(true);
      setError(null);
      const base = `${import.meta.env.BASE_URL}data`;

      try {
        const [summaryRaw, auditRaw, pairsRaw, humanRaw, nullRaw] = await Promise.all([
          fetchJson<SummaryMetrics>(`${base}/summary_metrics.json`),
          fetchJson<unknown>(`${base}/audit_dataset.json`),
          fetchJson<unknown>(`${base}/pair_evaluations.json`),
          fetchJson<unknown>(`${base}/human_claim_audit.json`),
          fetchJson<NullDistributionData>(`${base}/null_distribution.json`),
        ]);

        if (cancelled) return;

        setData({
          summaryMetrics: summaryRaw,
          auditDataset: unwrapArray<AuditDatasetRow>(auditRaw),
          pairEvaluations: unwrapArray<PairEvaluation>(pairsRaw),
          humanClaimAudit: unwrapArray<HumanClaimAuditRow>(humanRaw),
          nullDistribution: nullRaw,
        });
      } catch (err) {
        if (cancelled) return;
        const message = err instanceof Error ? err.message : 'Unknown data loading error';
        setError(message);
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    loadAll();
    return () => {
      cancelled = true;
    };
  }, [reloadTick]);

  const isMock = Boolean(
    data?.summaryMetrics.is_mock || data?.nullDistribution.is_mock
  );

  return { data, loading, error, isMock, reload };
}
