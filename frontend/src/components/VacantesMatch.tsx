import { Award, TriangleAlert, Target, Sparkles } from 'lucide-react';

import { Badge } from './ui/Badge';
import { JOB_ENGLISH_LEVEL_LABELS, type JobMatch } from '../types/jobs';

/**
 * VacantesMatch — the deep match of the selected posting.
 *
 * The pre-score of the list is a keyword overlap; this is the answer
 * that explains the fit: the score, a summary, the strengths, the gaps,
 * the English level the offer demands and the recommendation.
 *
 * The English level is reported as the posting states it: when the offer
 * does not say, it says "unknown" and the UI says so instead of
 * inventing a level.
 */

export type VacantesMatchProps = {
  match: JobMatch;
};

/** One line of the strengths / gaps list. */
function PointList({
  title,
  points,
  icon: Icon,
  tone,
}: {
  title: string;
  points: string[];
  icon: typeof Award;
  tone: string;
}) {
  if (points.length === 0) return null;
  return (
    <div>
      <p className="font-bold font-mono text-xs uppercase tracking-wide text-muted-foreground flex items-center gap-1.5">
        <Icon className={`w-3.5 h-3.5 ${tone}`} aria-hidden="true" />
        {title}
      </p>
      <ul className="mt-1.5 space-y-1">
        {points.map((point) => (
          <li key={point} className="text-sm leading-snug flex gap-2">
            <span aria-hidden="true" className="text-muted-foreground">
              •
            </span>
            <span>{point}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function VacantesMatch({ match }: VacantesMatchProps) {
  const scoreTone =
    match.score >= 70 ? 'text-success' : match.score >= 40 ? 'text-warning' : 'text-destructive';

  return (
    <div className="border-2 border-border bg-muted/40 p-4 space-y-4">
      <div className="flex items-center gap-4">
        <div className="shrink-0 text-center">
          <span className={`block text-4xl font-black font-mono ${scoreTone}`}>
            {match.score}
          </span>
          <span className="text-[10px] font-mono uppercase tracking-wide text-muted-foreground">
            match
          </span>
        </div>
        <div className="min-w-0 flex-1">
          <p className="font-bold font-mono text-xs uppercase tracking-wide text-muted-foreground flex items-center gap-1.5">
            <Sparkles className="w-3.5 h-3.5" aria-hidden="true" />
            Análisis contra tu CV
          </p>
          {match.summary && (
            <p className="text-sm mt-1 leading-snug">{match.summary}</p>
          )}
        </div>
      </div>

      <PointList
        title="Fortalezas"
        points={match.strengths}
        icon={Award}
        tone="text-success"
      />

      <PointList
        title="Brechas"
        points={match.gaps}
        icon={TriangleAlert}
        tone="text-warning"
      />

      <div>
        <p className="font-bold font-mono text-xs uppercase tracking-wide text-muted-foreground flex items-center gap-1.5">
          <Target className="w-3.5 h-3.5" aria-hidden="true" />
          Nivel de inglés exigido
        </p>
        <div className="mt-1.5">
          <Badge variant="outline" size="sm">
            {JOB_ENGLISH_LEVEL_LABELS[match.english_level_required] ??
              match.english_level_required}
          </Badge>
        </div>
      </div>

      {match.recommendation && (
        <div>
          <p className="font-bold font-mono text-xs uppercase tracking-wide text-muted-foreground">
            Recomendación
          </p>
          <p className="text-sm mt-1 leading-snug">{match.recommendation}</p>
        </div>
      )}
    </div>
  );
}

export default VacantesMatch;
