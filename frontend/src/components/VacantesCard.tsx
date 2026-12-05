import { Building2, MapPin, Clock } from 'lucide-react';

import { Badge } from './ui/Badge';
import {
  JOB_LANGUAGE_LABELS,
  JOB_MODALITY_LABELS,
  type JobPosting,
} from '../types/jobs';

/**
 * VacantesCard — one posting in the result list.
 *
 * The card carries exactly what the user needs to choose a vacancy:
 * the title, the company, the location, how long ago it was posted
 * (spec S3), the modality and the language of the offer (specs S5 and
 * S9) and the pre-score against the uploaded CV (spec S8).
 *
 * The pre-score is an *estimate* of the fit, not a judgement: it
 * measures the requirements of the posting (the technologies of its
 * title, of its criteria and of its description) that the CV covers.
 * The card says so, and it says when the estimate could only read the
 * title: the accurate number is the deep match, the one the user gets
 * when they open the posting.
 */

export type VacantesCardProps = {
  posting: JobPosting;
  /** True when this card is the one open in the detail panel. */
  selected: boolean;
  onSelect: () => void;
};

/** Colour of the pre-score badge, by how good the overlap is. */
function scoreVariant(score: number): 'success' | 'warning' | 'outline' {
  if (score >= 60) return 'success';
  if (score >= 30) return 'warning';
  return 'outline';
}

export function VacantesCard({ posting, selected, onSelect }: VacantesCardProps) {
  const matched = posting.prescore?.matched_keywords ?? [];
  const missing = posting.prescore?.missing_keywords ?? [];
  // What the estimate could read: the description only comes with the
  // listing of some sources (BuscoTrabajo and Get on Board publish it;
  // LinkedIn and Computrabajo do not).
  const hasDescription = Boolean(posting.description && posting.description.trim());
  const hasCriteria = Object.keys(posting.criteria ?? {}).length > 0;
  const estimateBasis = hasDescription
    ? 'el título, los criterios y la descripción'
    : hasCriteria
      ? 'el título y los criterios'
      : 'el título';

  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      aria-label={`Ver la vacante ${posting.title} en ${posting.company}`}
      className={`text-left p-4 border-2 transition-all w-full flex flex-col gap-3 ${
        selected
          ? 'border-primary bg-primary/10 shadow-[4px_4px_0_0_hsl(var(--primary))]'
          : 'border-border bg-card hover:border-primary/50'
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="font-bold font-serif text-foreground text-sm md:text-base leading-tight">
            {posting.title}
          </h3>
          <p className="text-xs text-muted-foreground mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="inline-flex items-center gap-1">
              <Building2 className="w-3 h-3" aria-hidden="true" />
              {posting.company || 'Empresa no indicada'}
            </span>
            <span className="inline-flex items-center gap-1">
              <MapPin className="w-3 h-3" aria-hidden="true" />
              {posting.location || 'Ubicación no indicada'}
            </span>
          </p>
        </div>

        {posting.prescore && (
          <Badge
            variant={scoreVariant(posting.prescore.score)}
            size="sm"
            className="shrink-0 font-mono"
            title="Estimación calculada con lo que la fuente publica en el listado"
          >
            ≈{posting.prescore.score}% estimado
          </Badge>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        {posting.age_text && (
          <Badge variant="info" size="sm" className="font-mono">
            <Clock className="w-3 h-3 mr-1" aria-hidden="true" />
            {posting.age_text}
          </Badge>
        )}
        <Badge variant="outline" size="sm">
          {JOB_MODALITY_LABELS[posting.modality] ?? posting.modality}
        </Badge>
        <Badge variant="outline" size="sm">
          {JOB_LANGUAGE_LABELS[posting.language] ?? posting.language}
        </Badge>
        <span className="text-[10px] font-mono uppercase tracking-wide text-muted-foreground">
          {posting.source}
        </span>
      </div>

      {matched.length > 0 && (
        <p className="text-[11px] text-muted-foreground leading-snug">
          <span className="font-bold font-mono uppercase tracking-wide">Coincide con tu CV: </span>
          {matched.join(', ')}
        </p>
      )}

      {missing.length > 0 && (
        <p className="text-[11px] text-muted-foreground leading-snug">
          <span className="font-bold font-mono uppercase tracking-wide">Te falta: </span>
          {missing.join(', ')}
        </p>
      )}

      {posting.prescore && (
        <p className="text-[10px] text-muted-foreground italic leading-snug">
          {hasDescription
            ? `Estimación sobre ${estimateBasis}. El número exacto es el match con IA, que ves al abrir la vacante.`
            : `Esta fuente no muestra la descripción: la estimación solo vio ${estimateBasis}, por eso el número puede quedar bajo. El número exacto es el match con IA, que ves al abrir la vacante.`}
        </p>
      )}
    </button>
  );
}

export default VacantesCard;
