import { useSyncExternalStore } from 'react';
import { Search, MapPin, Clock, Languages, Briefcase, ListOrdered, BookmarkPlus, Layers } from 'lucide-react';

import { Button } from './ui/Button';
import {
  getPerProviderLimit,
  setPerProviderLimit,
  subscribePerProviderLimit,
} from '../hooks/useJobSearch';
import {
  JOB_FRESHNESS_OPTIONS,
  JOB_LANGUAGE_OPTIONS,
  JOB_MODALITY_OPTIONS,
  JOB_PER_PROVIDER_LIMIT_OPTIONS,
  JOB_SORT_OPTIONS,
  type JobFreshnessId,
  type JobLanguageFilter,
  type JobModalityFilter,
  type JobSortOrder,
} from '../types/jobs';

/**
 * VacantesForm — the filters of the search.
 *
 * They mirror what the platforms of employment offer (spec S9): the
 * role, the location, how recent the posting must be, the language of
 * the offer (so vacancies the candidate cannot apply to are dropped,
 * spec S5) and the work modality.
 *
 * The ordering is the last control (spec S10): "mayor match primero"
 * needs the uploaded CV, so it stays disabled until the CV is loaded —
 * the backend answers 422 when `sort=match` arrives without a `cv_id`.
 *
 * The control of how many postings each source contributes is next to
 * the filters: ten was too short and the good matches were cut off at
 * the end of the list.
 *
 * Under the filters there is the control that saves the search
 * (spec S12): the user gives it a name and it is kept in the backend,
 * so it survives a restart and can be opened again later.
 */

export type VacantesFormProps = {
  keywords: string;
  onKeywordsChange: (value: string) => void;
  location: string;
  onLocationChange: (value: string) => void;
  freshness: JobFreshnessId;
  onFreshnessChange: (value: JobFreshnessId) => void;
  language: JobLanguageFilter;
  onLanguageChange: (value: JobLanguageFilter) => void;
  modality: JobModalityFilter;
  onModalityChange: (value: JobModalityFilter) => void;
  sort: JobSortOrder;
  onSortChange: (value: JobSortOrder) => void;
  /** True when a CV is loaded: the match ordering is then available. */
  hasCv: boolean;
  loading: boolean;
  onSubmit: () => void;
  /** Name the user gave to the search to save. */
  savedSearchName: string;
  onSavedSearchNameChange: (value: string) => void;
  /** True while the search is being saved in the backend. */
  savingSavedSearch: boolean;
  onSaveSearch: () => void;
};

const inputClass =
  'w-full border-2 border-border bg-card text-foreground p-2.5 font-sans text-sm focus:outline-none focus:ring-4 focus:ring-primary/20 placeholder:text-muted-foreground';

const selectClass = `${inputClass} appearance-none cursor-pointer`;

const labelClass =
  'font-bold font-mono text-xs uppercase tracking-wide text-muted-foreground flex items-center gap-1.5';

export function VacantesForm({
  keywords,
  onKeywordsChange,
  location,
  onLocationChange,
  freshness,
  onFreshnessChange,
  language,
  onLanguageChange,
  modality,
  onModalityChange,
  sort,
  onSortChange,
  hasCv,
  loading,
  onSubmit,
  savedSearchName,
  onSavedSearchNameChange,
  savingSavedSearch,
  onSaveSearch,
}: VacantesFormProps) {
  // The number of postings per source lives in a shared store: the
  // form owns the control and the hook owns the request (see
  // `useJobSearch`).
  const perProviderLimit = useSyncExternalStore(
    subscribePerProviderLimit,
    getPerProviderLimit,
    getPerProviderLimit,
  );

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit();
      }}
    >
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div className="flex flex-col gap-1.5">
          <label htmlFor="jobs-keywords" className={labelClass}>
            <Search className="w-3.5 h-3.5" /> Cargo o rol
          </label>
          <input
            id="jobs-keywords"
            type="text"
            value={keywords}
            onChange={(e) => onKeywordsChange(e.target.value)}
            placeholder={
              hasCv
                ? 'Opcional: vacío = buscar según tu CV'
                : 'e.g. desarrollador de software'
            }
            className={inputClass}
          />
        </div>

        <div className="flex flex-col gap-1.5">
          <label htmlFor="jobs-location" className={labelClass}>
            <MapPin className="w-3.5 h-3.5" /> Ubicación
          </label>
          <input
            id="jobs-location"
            type="text"
            value={location}
            onChange={(e) => onLocationChange(e.target.value)}
            placeholder="e.g. Cali, Valle del Cauca"
            className={inputClass}
          />
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="flex flex-col gap-1.5">
          <label htmlFor="jobs-freshness" className={labelClass}>
            <Clock className="w-3.5 h-3.5" /> Frescura
          </label>
          <select
            id="jobs-freshness"
            value={freshness}
            onChange={(e) => onFreshnessChange(e.target.value as JobFreshnessId)}
            className={selectClass}
          >
            {JOB_FRESHNESS_OPTIONS.map((option) => (
              <option key={option.id} value={option.id}>
                {option.label}
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-col gap-1.5">
          <label htmlFor="jobs-language" className={labelClass}>
            <Languages className="w-3.5 h-3.5" /> Idioma de la oferta
          </label>
          <select
            id="jobs-language"
            value={language}
            onChange={(e) => onLanguageChange(e.target.value as JobLanguageFilter)}
            className={selectClass}
          >
            {JOB_LANGUAGE_OPTIONS.map((option) => (
              <option key={option.id} value={option.id}>
                {option.label}
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-col gap-1.5">
          <label htmlFor="jobs-modality" className={labelClass}>
            <Briefcase className="w-3.5 h-3.5" /> Modalidad
          </label>
          <select
            id="jobs-modality"
            value={modality}
            onChange={(e) => onModalityChange(e.target.value as JobModalityFilter)}
            className={selectClass}
          >
            {JOB_MODALITY_OPTIONS.map((option) => (
              <option key={option.id} value={option.id}>
                {option.label}
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-col gap-1.5">
          <label htmlFor="jobs-per-provider-limit" className={labelClass}>
            <Layers className="w-3.5 h-3.5" /> Vacantes por fuente
          </label>
          <select
            id="jobs-per-provider-limit"
            value={perProviderLimit}
            onChange={(e) => setPerProviderLimit(Number(e.target.value))}
            className={selectClass}
            aria-label="Cuántas vacantes mostrar por fuente"
          >
            {JOB_PER_PROVIDER_LIMIT_OPTIONS.map((option) => (
              <option key={option.id} value={option.id}>
                {option.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 items-end">
        <div className="flex flex-col gap-1.5">
          <label htmlFor="jobs-sort" className={labelClass}>
            <ListOrdered className="w-3.5 h-3.5" /> Orden
          </label>
          <select
            id="jobs-sort"
            value={sort}
            onChange={(e) => onSortChange(e.target.value as JobSortOrder)}
            className={selectClass}
            disabled={!hasCv}
            aria-label="Orden del listado"
          >
            {JOB_SORT_OPTIONS.map((option) => (
              <option key={option.id} value={option.id} disabled={option.id === 'match' && !hasCv}>
                {option.label}
              </option>
            ))}
          </select>
          {!hasCv && (
            <p className="text-xs text-muted-foreground italic">
              * Cargá tu CV arriba para ordenar por match.
            </p>
          )}
        </div>

        <Button
          type="submit"
          variant="primary"
          size="lg"
          disabled={loading}
          className="w-full"
          aria-label="Buscar trabajo: buscar vacantes con los filtros indicados"
        >
          <Search className="w-4 h-4" aria-hidden="true" />
          {loading ? 'Buscando…' : 'Buscar trabajo'}
        </Button>
      </div>

      {/* Save the search (spec S12): it stays in the backend and can be
          opened again later, even after a restart. */}
      <div className="border-2 border-dashed border-border bg-muted p-3 flex flex-col sm:flex-row sm:items-end gap-3">
        <div className="flex flex-col gap-1.5 flex-1">
          <label htmlFor="jobs-saved-search-name" className={labelClass}>
            <BookmarkPlus className="w-3.5 h-3.5" /> Guardar esta búsqueda
          </label>
          <input
            id="jobs-saved-search-name"
            type="text"
            value={savedSearchName}
            onChange={(e) => onSavedSearchNameChange(e.target.value)}
            placeholder="e.g. Backend Python en Cali"
            className={inputClass}
          />
        </div>
        <Button
          type="button"
          variant="outline"
          disabled={savingSavedSearch || !keywords.trim()}
          onClick={onSaveSearch}
          aria-label="Guardar la búsqueda actual con el nombre indicado"
        >
          <BookmarkPlus className="w-4 h-4" aria-hidden="true" />
          {savingSavedSearch ? 'Guardando…' : 'Guardar búsqueda'}
        </Button>
      </div>
    </form>
  );
}

export default VacantesForm;
