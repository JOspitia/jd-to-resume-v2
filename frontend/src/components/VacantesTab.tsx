import { FileText, UploadCloud, Search } from 'lucide-react';
import type { ChangeEvent } from 'react';

import { Section } from './Section';
import { VacantesForm } from './VacantesForm';
import { VacantesList } from './VacantesList';
import { VacantesDetail } from './VacantesDetail';
import { VacantesMessage } from './VacantesMessage';
import { buttonVariants } from './ui/Button';
import { cn } from '../lib/utils';
import type { JobSearchState } from '../hooks/useJobSearch';
import type { JobPosting } from '../types/jobs';

/**
 * VacantesTab — the "Vacantes" section of the tool.
 *
 * It is the search of recent postings and the analysis of the one the
 * user picks:
 *
 *   1. the CV the postings are compared against (spec S8),
 *   2. the filters of the search (specs S5 and S9),
 *   3. the list, with the relative age and the pre-score (specs S3, S10),
 *   4. the detail of the selected posting and the deep match (spec S6),
 *   5. the action that takes the vacancy into the generation flow
 *      (spec S11).
 *
 * The state lives in `useJobSearch`, one level up, so switching to the
 * generation tab and coming back does not lose the uploaded CV.
 */

export type VacantesTabProps = {
  jobs: JobSearchState;
  /** Takes the chosen posting into the generation flow. */
  onRecreateCv: (posting: JobPosting) => void;
};

export function VacantesTab({ jobs, onRecreateCv }: VacantesTabProps) {
  const handleCvChange = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    void jobs.handleCvFile(file);
  };

  return (
    <div className="space-y-6">
      {/* 1. The CV every posting is compared against */}
      <Section number={1} title="TU CV PARA COMPARAR">
        <div className="space-y-3">
          <div className="border-2 border-dashed border-border bg-muted p-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
            <div className="min-w-0">
              <p className="font-bold flex items-center gap-2">
                <FileText className="w-4 h-4" aria-hidden="true" />
                {jobs.cvFile ? jobs.cvFile.name : 'Cargá tu CV (PDF)'}
              </p>
              <p className="text-xs text-muted-foreground mt-1 leading-snug">
                El PDF se lee en el servidor para comparar el match. Solo queda el texto
                en memoria, con expiración.
              </p>
            </div>

            <div className="flex items-center gap-2 shrink-0">
              <input
                id="jobs-cv-file"
                type="file"
                accept="application/pdf"
                className="hidden"
                onChange={handleCvChange}
                aria-label="Subir currículum en PDF para comparar con las vacantes"
              />
              <label
                htmlFor="jobs-cv-file"
                className={cn(
                  buttonVariants({ variant: 'primary', size: 'md' }),
                  'cursor-pointer',
                )}
              >
                <UploadCloud className="w-4 h-4" aria-hidden="true" />
                {jobs.cvStatus === 'uploading' ? 'Subiendo…' : 'Elegir PDF'}
              </label>
            </div>
          </div>

          {jobs.cvStatus === 'ready' && (
            <p className="text-xs font-mono uppercase tracking-wide text-success">
              CV cargado · {jobs.cvCharacters ?? 0} caracteres · idioma{' '}
              {jobs.cvLanguage ?? 'desconocido'}
            </p>
          )}

          {jobs.cvStatus === 'error' && jobs.cvError && (
            <VacantesMessage
              tone="error"
              title="No pudimos usar tu CV"
              message={jobs.cvError.message}
            />
          )}
        </div>
      </Section>

      {/* 2. The filters */}
      <Section number={2} title="BUSCAR VACANTES">
        <div className="space-y-4">
          <VacantesForm
            keywords={jobs.keywords}
            onKeywordsChange={jobs.setKeywords}
            location={jobs.location}
            onLocationChange={jobs.setLocation}
            freshness={jobs.freshness}
            onFreshnessChange={jobs.setFreshness}
            language={jobs.language}
            onLanguageChange={jobs.setLanguage}
            modality={jobs.modality}
            onModalityChange={jobs.setModality}
            sort={jobs.sort}
            onSortChange={jobs.setSort}
            hasCv={!!jobs.cvId}
            loading={jobs.status === 'searching'}
            onSubmit={() => void jobs.handleSearch()}
          />

          {jobs.status === 'error' && jobs.error && (
            <VacantesMessage
              tone="error"
              title="No pudimos buscar vacantes"
              message={jobs.error.message}
              actionLabel="Reintentar"
              onAction={jobs.handleRetry}
            />
          )}

          {jobs.status === 'idle' && (
            <VacantesMessage
              tone="info"
              title="Buscá una vacante"
              message="Escribí un cargo (por ejemplo “desarrollador de software”) y una ubicación, y tocá “Buscar trabajo”. Si subís tu CV antes, cada resultado trae su pre-match y podés ordenarlos por match."
            />
          )}
        </div>
      </Section>

      {/* 3. The list */}
      {(jobs.postings.length > 0 || jobs.status === 'searching') && (
        <Section number={3} title="RESULTADOS">
          <VacantesList
            postings={jobs.postings}
            meta={jobs.meta}
            selectedJobId={jobs.selectedJobId}
            onSelect={(jobId) => void jobs.handleSelectJob(jobId)}
            loading={jobs.status === 'searching'}
          />
        </Section>
      )}

      {/* 4. The selected posting */}
      {jobs.selectedJobId && (
        <Section number={4} title="LA VACANTE ELEGIDA">
          <VacantesDetail
            posting={jobs.detail}
            status={jobs.detailStatus}
            error={jobs.detailError}
            match={jobs.match}
            matchStatus={jobs.matchStatus}
            matchError={jobs.matchError}
            hasCv={!!jobs.cvId}
            onRetry={jobs.handleRetry}
            onMatch={() => void jobs.handleMatch()}
            onRecreate={onRecreateCv}
          />
        </Section>
      )}

      {!jobs.selectedJobId && jobs.status === 'success' && (
        <p className="text-xs text-muted-foreground italic text-center">
          <Search className="w-3.5 h-3.5 inline mr-1" aria-hidden="true" />
          Tocá una tarjeta del listado para ver la oferta completa y el match con tu CV.
        </p>
      )}
    </div>
  );
}

export default VacantesTab;
