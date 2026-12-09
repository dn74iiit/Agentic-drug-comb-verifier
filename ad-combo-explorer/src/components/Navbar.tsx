import {
  AlertTriangle,
  BarChart3,
  ClipboardCheck,
  Database,
  FlaskConical,
  GitCompareArrows,
  Radio,
  ServerOff,
} from 'lucide-react';

export type PageTab = 'overview' | 'inspector' | 'audit' | 'human' | 'robust';

interface NavbarProps {
  activeTab: PageTab;
  onTabChange: (tab: PageTab) => void;
  isMock: boolean;
  backendOnline: boolean | null;
  onCheckBackend: () => void;
  onOpenLiveEval?: () => void;
}

const NAV_ITEMS: Array<{
  id: PageTab;
  label: string;
  shortLabel: string;
  icon: typeof BarChart3;
}> = [
  { id: 'overview', label: 'Overview & Benchmark', shortLabel: 'Overview', icon: BarChart3 },
  { id: 'inspector', label: 'Pair Inspector', shortLabel: 'Pair Inspector', icon: GitCompareArrows },
  { id: 'audit', label: 'Data & KG Audit', shortLabel: 'Data & KG Audit', icon: Database },
  { id: 'human', label: '50-Claim Human Audit', shortLabel: 'Human Audit', icon: ClipboardCheck },
  { id: 'robust', label: 'Robustness', shortLabel: 'Robustness', icon: FlaskConical },
];

export function Navbar({
  activeTab,
  onTabChange,
  isMock,
  backendOnline,
  onCheckBackend,
  onOpenLiveEval,
}: NavbarProps) {
  return (
    <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
      <div className="border-b border-slate-200 bg-slate-900 px-4 py-1 text-center text-[11px] text-slate-100 sm:text-xs">
        Research prototype for a course project. Graph scores are not medical advice and do not show that any drug
        combination is safe or effective.
      </div>
      {isMock && (
        <div className="border-b border-amber-300 bg-amber-50 px-4 py-1.5 text-center text-xs sm:text-sm font-medium text-amber-950">
          <span className="inline-flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 text-amber-700 shrink-0" />
            <span className="font-mono tracking-tight">
              MOCK DATA — REPLACE public/data/*.json
            </span>
            <span className="hidden md:inline text-amber-800 font-normal">
              (Part A audit rows are workspace-grounded; Parts B–E metrics &amp; agent traces await final pipeline run)
            </span>
          </span>
        </div>
      )}

      <div className="mx-auto flex max-w-7xl flex-col gap-3 px-4 py-3 sm:px-6 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex items-center justify-between gap-3">
          <div>
            <h1 className="text-lg font-bold tracking-tight text-slate-900">
              AD-Combo Audit &amp; Verification Explorer
            </h1>
            <p className="text-xs text-slate-500">
              Coated-LLM Adversarial Audit · 3-Agent + PrimeKG Verification Pipeline
            </p>
          </div>

          <div className="flex items-center gap-2 lg:hidden">
            <button
              type="button"
              onClick={backendOnline ? onOpenLiveEval : onCheckBackend}
              title="Optional FastAPI live evaluation status"
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${
                backendOnline
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100'
                  : 'border-slate-200 bg-slate-100 text-slate-600 hover:bg-slate-200'
              }`}
            >
              {backendOnline ? (
                <>
                  <Radio className="h-3.5 w-3.5 text-emerald-600" />
                  <span>Live API</span>
                </>
              ) : (
                <>
                  <ServerOff className="h-3.5 w-3.5 text-slate-500" />
                  <span>Static JSON</span>
                </>
              )}
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <nav aria-label="Primary" className="flex flex-wrap items-center gap-1.5">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isActive = activeTab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onTabChange(item.id)}
                  className={`inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                    isActive
                      ? 'bg-slate-900 text-white shadow-sm'
                      : 'text-slate-700 hover:bg-slate-100 hover:text-slate-900'
                  }`}
                >
                  <Icon className="h-4 w-4 shrink-0" />
                  <span className="hidden sm:inline">{item.label}</span>
                  <span className="sm:hidden">{item.shortLabel}</span>
                </button>
              );
            })}
          </nav>

          <div className="hidden lg:flex items-center gap-2 pl-2 border-l border-slate-200">
            {backendOnline ? (
              <button
                type="button"
                onClick={onOpenLiveEval}
                className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-800 hover:bg-emerald-100 transition-colors"
              >
                <Radio className="h-3.5 w-3.5 text-emerald-600" />
                <span>Live Evaluate (FastAPI)</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={onCheckBackend}
                title="Optional backend — running purely from static public/data/*.json"
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 transition-colors"
              >
                <ServerOff className="h-3.5 w-3.5 text-slate-400" />
                <span>
                  {backendOnline === false
                    ? 'Static JSON Mode (API Offline)'
                    : 'Static JSON Mode · Live Eval'}
                </span>
              </button>
            )}
          </div>
        </div>
      </div>
    </header>
  );
}
