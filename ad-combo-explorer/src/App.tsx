import { useState } from 'react';
import { LiveEvalModal } from './components/LiveEvalModal';
import { Navbar, type PageTab } from './components/Navbar';
import { useProjectData } from './hooks/useProjectData';
import { DataAuditPage } from './pages/DataAuditPage';
import { HumanAuditPage } from './pages/HumanAuditPage';
import { OverviewPage } from './pages/OverviewPage';
import { PairInspectorPage } from './pages/PairInspectorPage';
import { RobustnessPage } from './pages/RobustnessPage';
import type { PairEvaluation } from './types/schema';

export default function App() {
  const { data, loading, error, isMock, reload } = useProjectData();
  const [activeTab, setActiveTab] = useState<PageTab>('overview');
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);
  const [liveModalOpen, setLiveModalOpen] = useState(false);
  const [livePairs, setLivePairs] = useState<PairEvaluation[]>([]);
  const [focusedPairId, setFocusedPairId] = useState<string | undefined>(undefined);

  const openLiveEval = () => {
    setLiveModalOpen(true);
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-slate-50 flex items-center justify-center text-slate-600 text-sm">
        Loading AD-Combo Audit &amp; Verification Explorer datasets...
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="min-h-screen bg-slate-50 flex flex-col items-center justify-center gap-3 p-6 text-center">
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 max-w-md">
          <h2 className="text-base font-semibold text-rose-900">Unable to load local JSON datasets</h2>
          <p className="mt-1 text-sm text-rose-700">{error ?? 'Missing data files in public/data/'}</p>
          <button
            type="button"
            onClick={reload}
            className="mt-4 rounded-lg bg-rose-700 px-4 py-2 text-sm font-medium text-white hover:bg-rose-800"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  const allPairs = [
    ...livePairs,
    ...data.pairEvaluations.filter(
      (p) => !livePairs.some((lp) => lp.pair_id === p.pair_id)
    ),
  ];

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <Navbar
        activeTab={activeTab}
        onTabChange={setActiveTab}
        isMock={isMock}
        backendOnline={backendOnline}
        onCheckBackend={openLiveEval}
        onOpenLiveEval={openLiveEval}
      />

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
        {activeTab === 'overview' && (
          <OverviewPage
            summaryMetrics={data.summaryMetrics}
            nullDistribution={data.nullDistribution}
          />
        )}
        {activeTab === 'inspector' && (
          <PairInspectorPage
            key={focusedPairId ?? 'default'}
            pairs={allPairs}
            initialPairId={focusedPairId}
            significanceThresholdZ={data.nullDistribution.significance_threshold_z}
          />
        )}
        {activeTab === 'audit' && <DataAuditPage auditDataset={data.auditDataset} />}
        {activeTab === 'human' && (
          <HumanAuditPage initialClaims={data.humanClaimAudit} />
        )}
        {activeTab === 'robust' && <RobustnessPage />}
      </main>

      <LiveEvalModal
        open={liveModalOpen}
        onClose={() => setLiveModalOpen(false)}
        backendOnline={backendOnline}
        onBackendStatusChange={(online) => setBackendOnline(online)}
        onEvaluatedPair={(pair) => {
          setLivePairs((prev) => [pair, ...prev.filter((p) => p.pair_id !== pair.pair_id)]);
          setFocusedPairId(pair.pair_id);
          setActiveTab('inspector');
        }}
      />
    </div>
  );
}
