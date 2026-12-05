import { FileText, UploadCloud, Search, FolderOpen, RefreshCw, Trash2 } from 'lucide-react';
import { type ChangeEvent } from 'react';

import { Section } from './Section';
import { VacantesForm } from './VacantesForm';
import { VacantesList } from './VacantesList';
import { VacantesDetail } from './VacantesDetail';
import { VacantesMessage } from './VacantesMessage';
import { Button, buttonVariants } from './ui/Button';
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
 *   4. the saved searches and the vacantes they found (specs S12, S13),
 *   5. the detail of the selected posting and the deep match (spec S6),
 *   6. the action that takes the vacancy into the generation flow
 *      (spec S11).
 *
 * The state lives in `useJobSearch`, one level up, so switching to the
 * generation tab and coming back does not lose the uploaded CV.
 */

export type VacantesTabProps = {
  jobs: JobSearchState;
  /** Takes the chosen posting into the generation flow. */
  onRecreateCv: (posting: JobPosting, notes: string) => void;
  /**
   * The CV already loaded in the generator (its name).
   *
   * The panel uses it to confirm that the CV is not going to be asked
   * for a second time when the vacancy travels to the generator.
   */
  generatorCvName: string | null;
};

export function VacantesTab({ jobs, onRecreateCv, generatorCvName }: VacantesTabProps) {
  const handleCvChange = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    void jobs.handleCvFile(file);
  };

  // The saved searches live in the backend: they are loaded when the
  // tab opens (they survive a restart, the tab does not have to).
  // The saved searches are loaded once by the hook itself (see
  // useJobSearch): they live in the backend and survive a restart, so
  // re-fetching them on every visit to the tab only spent the request
  // budget. The button in the section refreshes them on demand.

  const showResults =
    jobs.postings.length > 0 || jobs.status === 'searching' || jobs.newPostings.length > 0;

  const newPostingsTitle =
    jobs.savedSearches.find((saved) => saved.id === jobs.newPostingsSearchId)?.name ?? undefined;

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
            savedSearchName={jobs.savedSearchName}
            onSavedSearchNameChange={jobs.setSavedSearchName}
            savingSavedSearch={jobs.savingSavedSearch}
            onSaveSearch={() => void jobs.handleSaveSearch()}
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
      {showResults && (
        <Section number={3} title="RESULTADOS">
          <VacantesList
            postings={jobs.postings}
            meta={jobs.meta}
            selectedJobId={jobs.selectedJobId}
            onSelect={(jobId) => void jobs.handleSelectJob(jobId)}
            loading={jobs.status === 'searching'}
            newPostings={jobs.newPostings}
            newPostingsTitle={newPostingsTitle}
            hasMore={jobs.hasMore}
            loadingMore={jobs.loadingMore}
            loadMoreError={jobs.loadMoreError}
            onLoadMore={() => void jobs.handleLoadMore()}
          />
        </Section>
      )}

      {/* 4. The saved searches and their alerts (specs S12, S13) */}
      <Section
        number={4}
        title="BÚSQUEDAS GUARDADAS"
        action={
          <Button
            variant="outline"
            size="sm"
            onClick={() => void jobs.handleLoadSavedSearches()}
            aria-label="Actualizar la lista de búsquedas guardadas"
          >
            <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" /> Actualizar
          </Button>
        }
      >
        <div className="space-y-3">
          {jobs.savedSearchError && (
            <VacantesMessage
              tone={jobs.savedSearchError.kind === 'too_soon' ? 'warning' : 'error'}
              title={
                jobs.savedSearchError.kind === 'too_soon'
                  ? 'Esta búsqueda todavía no se puede consultar'
                  : 'No pudimos gestionar tus búsquedas guardadas'
              }
              message={jobs.savedSearchError.message}
            />
          )}

          {jobs.openedSavedSearchName && (
            <VacantesMessage
              tone="success"
              title="Búsqueda cargada en el formulario"
              message={`Cargamos “${jobs.openedSavedSearchName}” con sus filtros: tocá “Buscar trabajo” para ver las vacantes.`}
            />
          )}

          {jobs.savedSearches.length === 0 && jobs.savedSearchStatus !== 'loading' && (
            <VacantesMessage
              tone="info"
              title="Todavía no guardaste ninguna búsqueda"
              message="Escribí un cargo en el formulario de arriba, poné un nombre y tocá “Guardar búsqueda”. Después la podés volver a abrir y te avisamos de las vacantes nuevas."
            />
          )}

          {jobs.savedSearchStatus === 'loading' && (
            <p className="text-xs text-muted-foreground font-mono uppercase tracking-wide">
              Cargando tus búsquedas guardadas…
            </p>
          )}

          {jobs.savedSearches.length > 0 && (
            <ul className="space-y-3">
              {jobs.savedSearches.map((saved) => {
                const isPolling = jobs.pollingSavedSearchId === saved.id;
                return (
                  <li
                    key={saved.id}
                    className="border-2 border-border bg-card p-3 flex flex-col gap-2"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="font-bold break-words">{saved.name}</p>
                      {saved.new_count > 0 && (
                        <span className="font-mono text-xs uppercase tracking-wide border-2 border-success px-2 py-0.5">
                          {saved.new_count} nueva{saved.new_count === 1 ? '' : 's'}
                        </span>
                      )}
                    </div>

                    <p className="text-xs text-muted-foreground break-words">
                      {saved.keywords}
                      {saved.location ? ` · ${saved.location}` : ''}
                      {saved.language !== 'any' ? ` · idioma ${saved.language}` : ''}
                      {saved.modality !== 'any' ? ` · ${saved.modality}` : ''}
                    </p>

                    <p className="text-xs text-muted-foreground font-mono uppercase tracking-wide">
                      {saved.last_polled_at
                        ? `Última consulta: ${new Date(saved.last_polled_at).toLocaleString()}`
                        : 'Sin consultar todavía'}
                    </p>

                    <div className="flex flex-wrap gap-2">
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => jobs.handleOpenSavedSearch(saved.id)}
                        aria-label={`Abrir la búsqueda guardada ${saved.name}`}
                      >
                        <FolderOpen className="w-3.5 h-3.5" aria-hidden="true" /> Abrir
                      </Button>
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={isPolling}
                        onClick={() => void jobs.handlePollSavedSearch(saved.id)}
                        aria-label={`Buscar vacantes nuevas en la búsqueda guardada ${saved.name}`}
                      >
                        <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
                        {isPolling ? 'Buscando…' : 'Buscar nuevas'}
                      </Button>
                      <Button
                        variant="destructive"
                        size="sm"
                        onClick={() => void jobs.handleDeleteSavedSearch(saved.id)}
                        aria-label={`Borrar la búsqueda guardada ${saved.name}`}
                      >
                        <Trash2 className="w-3.5 h-3.5" aria-hidden="true" /> Borrar
                      </Button>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}

          <p className="text-xs text-muted-foreground italic">
            <Search className="w-3.5 h-3.5 inline mr-1" aria-hidden="true" />
            “Buscar nuevas” consulta la fuente de vacantes, que limita las consultas por IP:
            cada búsqueda se consulta como máximo una vez por hora (el piso es configurable
            en el backend) y el aviso dice cuándo se puede volver a consultar.
          </p>
        </div>
      </Section>

      {/* 5. The selected posting */}
      {jobs.selectedJobId && (
        <Section number={5} title="LA VACANTE ELEGIDA">
          <VacantesDetail
            posting={jobs.detail}
            fallbackPosting={
              jobs.postings.find((item) => item.id === jobs.selectedJobId) ?? null
            }
            status={jobs.detailStatus}
            error={jobs.detailError}
            match={jobs.match}
            matchStatus={jobs.matchStatus}
            matchError={jobs.matchError}
            hasCv={!!jobs.cvId}
            onRetry={jobs.handleRetry}
            onMatch={() => void jobs.handleMatch()}
            onRecreate={onRecreateCv}
            cvName={jobs.cvFile?.name ?? null}
            generatorCvName={generatorCvName}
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
