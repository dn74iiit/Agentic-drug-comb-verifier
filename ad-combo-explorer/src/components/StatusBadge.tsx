import { CheckCircle2, AlertTriangle, XCircle, HelpCircle, Clock } from 'lucide-react';

export type BadgeVariant =
  | 'emerald'
  | 'rose'
  | 'amber'
  | 'blue'
  | 'purple'
  | 'slate';

const VARIANT_CLASSES: Record<BadgeVariant, string> = {
  emerald: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  rose: 'bg-rose-50 text-rose-800 border-rose-200',
  amber: 'bg-amber-50 text-amber-900 border-amber-300',
  blue: 'bg-sky-50 text-sky-800 border-sky-200',
  purple: 'bg-purple-50 text-purple-800 border-purple-200',
  slate: 'bg-slate-100 text-slate-700 border-slate-300',
};

export function variantForStatus(label: string): BadgeVariant {
  switch (label) {
    case 'Positive':
    case 'Supported':
    case 'Kept':
    case 'True':
      return 'emerald';
    case 'Negative':
    case 'Contradicted':
    case 'Refuted':
    case 'Retracted':
    case 'Non-AD':
    case 'Label Conflict':
    case 'False':
      return 'rose';
    case 'Unverifiable':
    case 'Unsupported':
    case 'Non-Drug/Toxin':
    case 'Duplicate':
    case 'Unclear':
    case 'DDI':
      return 'amber';
    case 'Pending':
    default:
      return 'slate';
  }
}

interface StatusBadgeProps {
  label: string;
  variant?: BadgeVariant;
  showIcon?: boolean;
  mono?: boolean;
  size?: 'sm' | 'md';
}

export function StatusBadge({
  label,
  variant,
  showIcon = true,
  mono = false,
  size = 'sm',
}: StatusBadgeProps) {
  const resolved = variant ?? variantForStatus(label);
  const sizeClass = size === 'sm' ? 'px-2.5 py-0.5 text-xs' : 'px-3 py-1 text-sm';

  const Icon = (() => {
    if (resolved === 'emerald') return CheckCircle2;
    if (resolved === 'rose') return XCircle;
    if (resolved === 'amber') return AlertTriangle;
    if (label === 'Pending') return Clock;
    return HelpCircle;
  })();

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border font-medium whitespace-nowrap ${VARIANT_CLASSES[resolved]} ${sizeClass} ${mono ? 'font-mono' : ''}`}
    >
      {showIcon && <Icon className="h-3.5 w-3.5 shrink-0" />}
      <span>{label}</span>
    </span>
  );
}
