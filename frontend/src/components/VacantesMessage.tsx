import { TriangleAlert, Info, RotateCcw } from 'lucide-react';

import { Button } from './ui/Button';

/**
 * VacantesMessage — the one box every message of the tab goes through.
 *
 * The vacancy search talks to a provider that throttles and to a backend
 * that expires the uploaded CV, so the UI has to be able to say four
 * different things: something went wrong (and here is what to do), the
 * answer is cached and might be old, a poll has to wait for its floor,
 * or here is a neutral note. They share the same shape, so they share
 * the same component.
 */

export type VacantesMessageTone = 'error' | 'warning' | 'info' | 'success';

export type VacantesMessageProps = {
  tone: VacantesMessageTone;
  title: string;
  message: string;
  /** Label of the optional action (usually "Reintentar"). */
  actionLabel?: string;
  onAction?: () => void;
};

const TONE_CLASS: Record<VacantesMessageTone, string> = {
  error: 'bg-destructive/10 border-destructive text-foreground',
  warning: 'bg-warning/10 border-warning text-foreground',
  info: 'bg-info/10 border-info text-foreground',
  success: 'bg-success/10 border-success text-foreground',
};

export function VacantesMessage({
  tone,
  title,
  message,
  actionLabel,
  onAction,
}: VacantesMessageProps) {
  const Icon = tone === 'info' ? Info : TriangleAlert;

  return (
    <div
      role={tone === 'error' ? 'alert' : 'status'}
      className={`border-2 p-4 flex items-start gap-3 ${TONE_CLASS[tone]}`}
    >
      <Icon className="w-5 h-5 shrink-0 mt-0.5" aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <p className="font-bold font-mono text-xs uppercase tracking-wide">{title}</p>
        <p className="text-sm mt-1 leading-snug break-words">{message}</p>
        {actionLabel && onAction && (
          <Button
            onClick={onAction}
            variant="outline"
            size="sm"
            className="mt-3"
            aria-label={actionLabel}
          >
            <RotateCcw className="w-3.5 h-3.5" aria-hidden="true" />
            {actionLabel}
          </Button>
        )}
      </div>
    </div>
  );
}

export default VacantesMessage;
