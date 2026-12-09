import { useState } from 'react';
import { Play, ServerOff, X } from 'lucide-react';
import type { PairEvaluation } from '../types/schema';

interface LiveEvalModalProps {
  open: boolean;
  onClose: () => void;
  backendOnline: boolean | null;
  onBackendStatusChange: (online: boolean) => void;
  onEvaluatedPair: (pair: PairEvaluation) => void;
}

const API_URL = 'http://127.0.0.1:8000/api/evaluate';

export function LiveEvalModal({
  open,
  onClose,
  backendOnline,
  onBackendStatusChange,
  onEvaluatedPair,
}: LiveEvalModalProps) {
  const [drugA, setDrugA] = useState('Memantine');
  const [drugB, setDrugB] = useState('Donepezil');
  const [submitting, setSubmitting] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  if (!open) return null;

  async function handleEvaluate(e: React.FormEvent) {
    e.preventDefault();
    if (!drugA.trim() || !drugB.trim()) return;

    setSubmitting(true);
    setStatusMessage(null);

    try {
      const res = await fetch(API_URL, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ drug_a: drugA.trim(), drug_b: drugB.trim() }),
      });

      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }

      const payload = (await res.json()) as {
        mode?: string;
        evaluation?: PairEvaluation;
      };

      onBackendStatusChange(true);
      if (payload.evaluation) {
        onEvaluatedPair(payload.evaluation);
        onClose();
      } else {
        setStatusMessage('Backend responded without an evaluation payload.');
      }
    } catch {
      onBackendStatusChange(false);
      setStatusMessage(
        'Optional FastAPI backend is offline. Live evaluation is disabled cleanly — static JSON views remain fully active.'
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="live-eval-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-xs"
    >
      <div className="w-full max-w-md rounded-xl border border-slate-200 bg-white p-5 shadow-xl">
        <div className="flex items-center justify-between border-b border-slate-100 pb-3">
          <div>
            <h2 id="live-eval-title" className="text-base font-semibold text-slate-900">
              Optional Live Pair Evaluation
            </h2>
            <p className="text-xs text-slate-500 font-mono">POST /api/evaluate (FastAPI)</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            className="rounded-lg p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-900"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleEvaluate} className="mt-4 space-y-3">
          <div>
            <label htmlFor="live-drug-a" className="block text-xs font-semibold text-slate-700 mb-1">
              Drug A
            </label>
            <input
              id="live-drug-a"
              type="text"
              value={drugA}
              onChange={(e) => setDrugA(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-sky-500 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="live-drug-b" className="block text-xs font-semibold text-slate-700 mb-1">
              Drug B
            </label>
            <input
              id="live-drug-b"
              type="text"
              value={drugB}
              onChange={(e) => setDrugB(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-sky-500 focus:outline-none"
            />
          </div>

          {statusMessage && (
            <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
              <ServerOff className="h-4 w-4 shrink-0 mt-0.5 text-amber-700" />
              <div>
                <p>{statusMessage}</p>
                <p className="mt-1 font-mono text-[11px] text-amber-800">
                  Start locally inside ad-combo-explorer: uvicorn backend.main:app --port 8000
                </p>
              </div>
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Close
            </button>
            {backendOnline === false && (
              <button
                type="submit"
                disabled={submitting}
                className="inline-flex items-center gap-1.5 rounded-lg border border-sky-300 bg-sky-50 px-3 py-2 text-xs font-semibold text-sky-900 hover:bg-sky-100 disabled:opacity-50"
              >
                <Play className="h-3.5 w-3.5" />
                <span>{submitting ? 'Checking...' : 'Retry Backend'}</span>
              </button>
            )}
            <button
              type="submit"
              disabled={submitting || backendOnline === false}
              className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              <span>
                {submitting
                  ? 'Evaluating...'
                  : backendOnline === false
                    ? 'Backend Offline (Disabled)'
                    : 'Run Live Evaluation'}
              </span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
