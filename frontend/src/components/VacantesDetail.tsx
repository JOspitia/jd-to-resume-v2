import { useState } from 'react';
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
  /**
   * The same posting as the result list knows it, used when the detail
   * request fails.
   *
   * The list already carries the title, the company, the location and
   * the age of every posting. When the provider throttles the detail
   * request, the user must still be able to take the vacancy into the
   * generation flow: refusing would hide the action behind a failure
   * that has nothing to do with it.
   */
  fallbackPosting: JobPosting | null;
  status: JobDetailStatus;
  error: JobsError | null;
  match: JobMatch | null;
  matchStatus: JobMatchStatus;
  matchError: JobsError | null;
  /** True when a CV is loaded: without one there is nothing to match. */
  hasCv: boolean;
  onRetry: () => void;
  onMatch: () => void;
  onRecreate: (posting: JobPosting, notes: string) => void;
  /** The CV loaded in this tab (its name, for the confirmation). */
  cvName: string | null;
  /**
   * The CV loaded in the generator (its name, for the confirmation).
   *
   * When there is one, that is the CV the generation uses: it was the
   * user's explicit choice in the other tab.
   */
  generatorCvName: string | null;
};

/**
 * The short confirmation about the CV the generator is going to use.
 *
 * The user asked for it: after "Recrear CV por oferta" the generator
 * must not ask for the CV again — the one uploaded here is already
 * loaded. When the generator has a CV of its own, that one stays.
 */
function CvHandoffNote({
  cvName,
  generatorCvName,
}: {
  cvName: string | null;
  generatorCvName: string | null;
}) {
  if (generatorCvName) {
    return (
      <p className="text-xs text-muted-foreground">
        El generador de CV ya tiene «{generatorCvName}» cargado: se va a usar ese, no
        te lo vamos a volver a pedir.
      </p>
    );
  }
  if (cvName) {
    return (
      <p className="text-xs text-muted-foreground">
        Tu CV «{cvName}» se carga solo en el generador: no te lo vamos a volver a
        pedir.
      </p>
    );
  }
  return (
    <p className="text-xs text-muted-foreground italic">
      * Sin CV cargado: el generador te lo va a pedir.
    </p>
  );
}

export function VacantesDetail({
  posting,
  fallbackPosting,
  status,
  error,
  match,
  matchStatus,
  matchError,
  hasCv,
  onRetry,
  onMatch,
  onRecreate,
  cvName,
  generatorCvName,
}: VacantesDetailProps) {
  /**
   * Notes the user writes before regenerating the CV for this vacancy.
   *
   * They are facts the user provides (for example "sí conozco el sistema
   * SIIS"), so they belong to the posting: switching to another vacancy
   * starts empty instead of silently reusing the previous notes. The
   * notes are keyed by posting id and read during render, so no effect is
   * needed to reset them.
   */
  const postingId = posting?.id ?? fallbackPosting?.id ?? null;
  const [notesState, setNotesState] = useState<{ id: string | null; text: string }>({
    id: null,
    text: '',
  });
  const notes = notesState.id === postingId ? notesState.text : '';
  const setNotes = (text: string) => setNotesState({ id: postingId, text });

  if (status === 'loading') {
    return (
      <p className="text-sm text-muted-foreground font-mono uppercase tracking-wide">
        Cargando la vacante…
      </p>
    );
  }

  if (status === 'error' && error) {
    // The list already knows the basics of this posting. When the detail
    // request is refused, the user keeps the action that matters — take
    // the vacancy into the generation flow — instead of hitting a wall.
    if (fallbackPosting) {
      return (
        <div className="space-y-4">
          <VacantesMessage
            tone="error"
            title="No pudimos cargar la vacante completa"
            message={`${error.message} Te mostramos lo que ya teníamos del listado.`}
            actionLabel="Reintentar"
            onAction={onRetry}
          />
          <div className="border-2 border-border bg-card p-4 space-y-3">
            <h3 className="font-bold font-serif text-foreground text-sm md:text-base leading-tight">
              {fallbackPosting.title}
            </h3>
            <p className="text-xs text-muted-foreground flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="inline-flex items-center gap-1">
                <Building2 className="w-3 h-3" aria-hidden="true" />
                {fallbackPosting.company || 'Empresa no indicada'}
              </span>
              <span className="inline-flex items-center gap-1">
                <MapPin className="w-3 h-3" aria-hidden="true" />
                {fallbackPosting.location || 'Ubicación no indicada'}
              </span>
            </p>
            <div className="flex flex-wrap items-center gap-1.5">
              {fallbackPosting.age_text && (
                <Badge variant="info" size="sm" className="font-mono">
                  <Clock className="w-3 h-3 mr-1" aria-hidden="true" />
                  {fallbackPosting.age_text}
                </Badge>
              )}
              <Badge variant="outline" size="sm">
                {JOB_MODALITY_LABELS[fallbackPosting.modality] ?? fallbackPosting.modality}
              </Badge>
              {fallbackPosting.url && (
                <a
                  href={fallbackPosting.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 text-xs font-mono uppercase tracking-wide text-primary hover:underline"
                >
                  <ExternalLink className="w-3.5 h-3.5" aria-hidden="true" />
                  Ver la oferta original
                </a>
              )}
            </div>
            <Button
              onClick={() => onRecreate(fallbackPosting, notes)}
              variant="primary"
              size="md"
              className="w-full"
              aria-label="Recrear CV por oferta: llevarla al generador de CV"
            >
              <Wand2 className="w-4 h-4" aria-hidden="true" />
              Recrear CV por oferta
            </Button>
            <CvHandoffNote cvName={cvName} generatorCvName={generatorCvName} />
            <p className="text-xs text-muted-foreground italic">
              * Sin la descripción completa, el CV se arma con los datos del listado.
            </p>
          </div>
        </div>
      );
    }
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
      <div className="border-t-2 border-border pt-4 space-y-3">
        <div>
          <label
            htmlFor="vacancy-notes"
            className="block font-bold font-mono text-xs uppercase tracking-wide text-muted-foreground"
          >
            Notas para esta vacante (opcional)
          </label>
          <p className="text-xs text-muted-foreground mt-1 leading-snug">
            Corregí o ampliá lo que el match no vio: lo que escribas acá entra al prompt
            como dato tuyo. No hace falta repetir lo que ya está en tu CV.
          </p>
          <textarea
            id="vacancy-notes"
            value={notes}
            onChange={(event) => setNotes(event.target.value)}
            rows={4}
            placeholder="Ej.: sí conozco el sistema SIIS. Mi trabajo anterior fue directamente con hospitales y clínicas."
            className="mt-2 w-full border-2 border-border bg-card p-3 text-sm leading-relaxed"
          />
          <p className="text-xs text-muted-foreground italic mt-1">
            * El modelo no puede inventar cifras, porcentajes ni cantidades: solo usa
            lo que está en tu CV o lo que escribas acá.
          </p>
        </div>
        <Button
          onClick={() => onRecreate(posting, notes)}
          variant="primary"
          size="md"
          className="w-full"
          aria-label="Recrear CV por oferta: llevarla al generador de CV"
        >
          <Wand2 className="w-4 h-4" aria-hidden="true" />
          Recrear CV por oferta
        </Button>
        <CvHandoffNote cvName={cvName} generatorCvName={generatorCvName} />
        <p className="text-xs text-muted-foreground italic">
          * Lleva esta oferta al generador de CV: completa la descripción de la vacante,
          el cargo objetivo y tus notas, y te deja listo para generar.
        </p>
      </div>
    </div>
  );
}

export default VacantesDetail;
