import { VacantesCard } from './VacantesCard';
import { VacantesMessage } from './VacantesMessage';
import type { JobPosting, JobSearchMeta } from '../types/jobs';

/**
 * VacantesList — the result list of the search.
 *
 * It shows the list and, above it, how the answer was obtained: the
 * source, how many postings came back and whether they were served
 * from the cache. A stale answer (the provider is throttling and the
 * backend served an expired cache entry) says so explicitly: those
 * postings may be out of date, and the user has to know it.
 */

export type VacantesListProps = {
  postings: JobPosting[];
  meta: JobSearchMeta | null;
  selectedJobId: string | null;
  onSelect: (jobId: string) => void;
  /** True while a search is running (the previous list stays visible). */
  loading: boolean;
};

export function VacantesList({
  postings,
  meta,
  selectedJobId,
  onSelect,
  loading,
}: VacantesListProps) {
  if (postings.length === 0) {
    if (loading) return null;
    return (
      <VacantesMessage
        tone="info"
        title="Sin resultados"
        message="No encontramos vacantes con esos filtros. Probá con menos filtros (por ejemplo, quitá la frescura o el idioma) o con un cargo más general."
      />
    );
  }

  return (
    <div className="space-y-4">
      {meta?.stale && (
        <VacantesMessage
          tone="warning"
          title="Resultados en caché"
          message="Mostramos resultados en caché, podrían estar desactualizados: la fuente de vacantes está saturada y estamos sirviendo una respuesta vieja."
        />
      )}

      {!meta?.stale && meta?.cached && (
        <p className="text-xs text-muted-foreground font-mono uppercase tracking-wide">
          Fuente: {meta.source} · {meta.count} vacantes · servidas desde la caché
        </p>
      )}

      {meta && !meta.cached && !meta.stale && (
        <p className="text-xs text-muted-foreground font-mono uppercase tracking-wide">
          Fuente: {meta.source} · {meta.count} vacantes
        </p>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        {postings.map((posting) => (
          <VacantesCard
            key={posting.id}
            posting={posting}
            selected={posting.id === selectedJobId}
            onSelect={() => onSelect(posting.id)}
          />
        ))}
      </div>
    </div>
  );
}

export default VacantesList;
