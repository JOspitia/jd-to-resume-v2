import { ExternalLink, FileText, Sparkles, Users, Wand2, Building2, MapPin, Clock } from 'lucide-react';

import { Button } from './ui/Button';
import { Badge } from './ui/Badge';
import { VacantesMatch } from './VacantesMatch';
import { VacantesMessage } from './VacantesMessage';
import {
  JOB_LANGUAGE_LABELS,
  JOB_MODALITY_LABELS,
  type JobMatch,
  type JobPosting,
} from '../types/jobs';
import type {
  JobDetailStatus,
  JobMatchStatus,
  JobsError,
} from '../hooks/useJobSearch';

/**
 * VacantesDetail — the panel of the selected posting.
 *
 * It holds the data of the offer (description, criteria, applicants),
 * the deep match against the uploaded CV and the action that takes the
 * vacancy into the generation flow (spec S11).
 *
 * The offer data comes from `GET /api/jobs/{job_id}`: the list answers
 * with the summary of every posting, the detail endpoint answers with
 * the full one.
 */

export type VacantesDetailProps = {
  posting: JobPosting | null;
  status: JobDetailStatus;
  error: JobsError | null;
  match: JobMatch | null;
  matchStatus: JobMatchStatus;
  matchError: JobsError | null;
  /** True when a CV is loaded: without one there is nothing to match. */
  hasCv: boolean;
  onRetry: () => void;
  onMatch: () => void;
  onRecreate: (posting: JobPosting) => void;
};

export function VacantesDetail({
  posting,
  status,
  error,
  match,
  matchStatus,
  matchError,
  hasCv,
  onRetry,
  onMatch,
  onRecreate,
}: VacantesDetailProps) {
  if (status === 'loading') {
    return (
      <p className="text-sm text-muted-foreground font-mono uppercase tracking-wide">
        Cargando la vacante…
      </p>
    );
  }

  if (status === 'error' && error) {
    return (
      <VacantesMessage
        tone="error"
        title="No pudimos cargar la vacante"
        message={error.message}
        actionLabel="Reintentar"
        onAction={onRetry}
      />
    );
  }

  if (!posting) {
    return (
      <VacantesMessage
        tone="info"
        title="Elegí una vacante"
        message="Tocá una tarjeta del listado para ver la descripción completa de la oferta, compararla con tu CV y recrear el CV a partir de ella."
      />
    );
  }

  const criteria = Object.entries(posting.criteria ?? {});

  return (
    <div className="space-y-5">
      {/* Header */}
      <div>
        <h3 className="text-lg md:text-xl font-bold font-serif text-foreground leading-tight">
          {posting.title}
        </h3>
        <p className="text-sm text-muted-foreground mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="inline-flex items-center gap-1">
            <Building2 className="w-3.5 h-3.5" aria-hidden="true" />
            {posting.company || 'Empresa no indicada'}
          </span>
          <span className="inline-flex items-center gap-1">
            <MapPin className="w-3.5 h-3.5" aria-hidden="true" />
            {posting.location || 'Ubicación no indicada'}
          </span>
        </p>
        <div className="flex flex-wrap items-center gap-1.5 mt-3">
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
        {posting.url && (
          <a
            href={posting.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 text-xs font-mono uppercase tracking-wide text-primary hover:underline mt-3"
          >
            <ExternalLink className="w-3.5 h-3.5" aria-hidden="true" />
            Ver la oferta original
          </a>
        )}
      </div>

      {/* Description */}
      <div>
        <p className="font-bold font-mono text-xs uppercase tracking-wide text-muted-foreground flex items-center gap-1.5">
          <FileText className="w-3.5 h-3.5" aria-hidden="true" />
          Descripción de la oferta
        </p>
        {posting.description && posting.description.trim() ? (
          <p className="text-sm mt-2 leading-relaxed whitespace-pre-line">
            {posting.description}
          </p>
        ) : (
          <p className="text-sm text-muted-foreground italic mt-2">
            La fuente no devolvió la descripción de esta oferta.
          </p>
        )}
      </div>

      {/* Criteria */}
      {criteria.length > 0 && (
        <div>
          <p className="font-bold font-mono text-xs uppercase tracking-wide text-muted-foreground">
            Criterios
          </p>
          <dl className="mt-2 grid grid-cols-1 sm:grid-cols-2 gap-2">
            {criteria.map(([name, value]) => (
              <div
                key={name}
                className="border-2 border-border bg-card px-3 py-2"
              >
                <dt className="text-[10px] font-mono uppercase tracking-wide text-muted-foreground">
                  {name}
                </dt>
                <dd className="text-sm font-medium">{value}</dd>
              </div>
            ))}
          </dl>
        </div>
      )}

      {/* Applicants */}
      {posting.applicants_text && (
        <div>
          <p className="font-bold font-mono text-xs uppercase tracking-wide text-muted-foreground flex items-center gap-1.5">
            <Users className="w-3.5 h-3.5" aria-hidden="true" />
            Postulaciones
          </p>
          <p className="text-sm mt-1">{posting.applicants_text}</p>
        </div>
      )}

      {/* Deep match */}
      <div className="border-t-2 border-border pt-4 space-y-3">
        <Button
          onClick={onMatch}
          variant="secondary"
          size="md"
          className="w-full"
          disabled={matchStatus === 'loading'}
          aria-label="Analizar match con mi CV contra esta vacante"
        >
          <Sparkles className="w-4 h-4" aria-hidden="true" />
          {matchStatus === 'loading'
            ? 'Analizando el match…'
            : match
              ? 'Volver a analizar el match'
              : 'Analizar match con mi CV'}
        </Button>

        {!hasCv && (
          <p className="text-xs text-muted-foreground italic">
            * Subí tu CV arriba para comparar el match con esta oferta.
          </p>
        )}

        {matchStatus === 'error' && matchError && (
          <VacantesMessage
            tone="error"
            title="No pudimos calcular el match"
            message={matchError.message}
            actionLabel="Reintentar"
            onAction={onRetry}
          />
        )}

        {matchStatus === 'success' && match && <VacantesMatch match={match} />}
      </div>

      {/* Take the vacancy into the generation flow */}
      <div className="border-t-2 border-border pt-4">
        <Button
          onClick={() => onRecreate(posting)}
          variant="primary"
          size="md"
          className="w-full"
          aria-label="Recrear CV por oferta: llevarla al generador de CV"
        >
          <Wand2 className="w-4 h-4" aria-hidden="true" />
          Recrear CV por oferta
        </Button>
        <p className="text-xs text-muted-foreground italic mt-2">
          * Lleva esta oferta al generador de CV: completa la descripción de la vacante
          y el cargo objetivo, y te deja listo para generar.
        </p>
      </div>
    </div>
  );
}

export default VacantesDetail;
