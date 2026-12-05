import { VacantesCard } from './VacantesCard';
import { VacantesMessage } from './VacantesMessage';
import { Button } from './ui/Button';
import type { JobsError } from '../hooks/useJobSearch';
import type { JobPosting, JobSearchMeta, NewJobPosting } from '../types/jobs';

/**
 * VacantesList — the result list of the search.
 *
 * It shows the list and, above it, how the answer was obtained: the
 * source, how many postings came back and whether they were served
 * from the cache. A stale answer (the provider is throttling and the
 * backend served an expired cache entry) says so explicitly: those
 * postings may be out of date, and the user has to know it.
 *
 * It also shows the breakdown of the sources: every source that
 * answered, with how many postings it contributed, and every source
 * that did not answer, with the reason it gave. The UI never claims
 * that a source answered when it did not.
 *
 * It also carries the postings the last poll of a saved search found
 * (spec S13): they are not part of the current search, so they get
 * their own block with their own title instead of being mixed into
 * the results.
 */

export type VacantesListProps = {
  postings: JobPosting[];
  meta: JobSearchMeta | null;
  selectedJobId: string | null;
  onSelect: (jobId: string) => void;
  /** True while a search is running (the previous list stays visible). */
  loading: boolean;
  /** Postings the last poll of a saved search found (spec S13). */
  newPostings?: NewJobPosting[];
  /** Name of the saved search the new postings belong to. */
  newPostingsTitle?: string;
  /** True while the next page is being fetched. */
  loadingMore?: boolean;
  /** True when the provider may still have more pages for this query. */
  hasMore?: boolean;
  /** Fetches the next page and appends it to the list. */
  onLoadMore?: () => void;
  /** Why the last "Cargar más" failed, if it did. */
  loadMoreError?: JobsError | null;
};

export function VacantesList({
  postings,
  meta,
  selectedJobId,
  onSelect,
  loading,
  newPostings = [],
  newPostingsTitle,
  loadingMore = false,
  hasMore = false,
  onLoadMore,
  loadMoreError = null,
}: VacantesListProps) {
  // The breakdown of the sources: what answered and what did not. An
  // older backend does not send them, and the list works without them.
  const sources = meta?.sources ?? [];
  const failures = meta?.failures ?? [];

  const newPostingsBlock =
    newPostings.length > 0 ? (
      <div className="border-2 border-success p-3 space-y-2">
        <p className="font-bold font-mono text-xs uppercase tracking-wide text-foreground">
          Vacantes nuevas
          {newPostingsTitle ? ` · ${newPostingsTitle}` : ''} ({newPostings.length})
        </p>
        <ul className="space-y-2">
          {newPostings.map((posting) => (
            <li key={posting.id} className="text-sm leading-snug">
              <a
                href={posting.url}
                target="_blank"
                rel="noreferrer"
                className="font-bold underline break-words"
              >
                {posting.title}
              </a>
              <span className="text-muted-foreground">
                {' '}
                · {posting.company || 'Empresa no indicada'} ·{' '}
                {posting.location || 'Ubicación no indicada'}
              </span>
              {posting.age_text && (
                <span className="text-xs text-muted-foreground"> · {posting.age_text}</span>
              )}
            </li>
          ))}
        </ul>
      </div>
    ) : null;

  if (postings.length === 0) {
    if (loading) return null;
    if (newPostingsBlock) return newPostingsBlock;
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
      {newPostingsBlock}

      {meta?.stale && (
        <VacantesMessage
          tone="warning"
          title="Resultados en caché"
          message="Mostramos resultados en caché, podrían estar desactualizados: la fuente de vacantes está saturada y estamos sirviendo una respuesta vieja."
        />
      )}

      {meta && !meta.stale && (
        <p className="text-xs text-muted-foreground font-mono uppercase tracking-wide">
          Fuente: {meta.source} · {meta.count} vacantes
          {meta.cached ? ' · servidas desde la caché' : ''}
        </p>
      )}

      {sources.length > 0 && (
        <p className="text-xs text-muted-foreground font-mono uppercase tracking-wide break-words">
          Fuentes: {sources.map((item) => `${item.source} ${item.count}`).join(' · ')}
        </p>
      )}

      {failures.length > 0 && (
        <div className="border-2 border-warning p-3 space-y-1">
          <p className="font-bold font-mono text-xs uppercase tracking-wide text-foreground">
            Fuentes que no respondieron
          </p>
          <ul className="space-y-1">
            {failures.map((failure) => (
              <li key={failure.source} className="text-xs leading-snug break-words">
                <span className="font-mono uppercase tracking-wide">{failure.source}</span> no
                respondió: {failure.reason}
              </li>
            ))}
          </ul>
        </div>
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

      {loadMoreError && (
        <VacantesMessage
          tone="error"
          title="No pudimos cargar más vacantes"
          message={loadMoreError.message}
          actionLabel="Reintentar"
          onAction={onLoadMore}
        />
      )}

      {hasMore && onLoadMore && (
        <div className="flex flex-col items-center gap-2 pt-1">
          <Button
            onClick={onLoadMore}
            variant="secondary"
            size="md"
            disabled={loadingMore}
            aria-label="Cargar más vacantes de esta búsqueda"
          >
            {loadingMore ? 'Cargando más…' : 'Cargar más'}
          </Button>
          <p className="text-xs text-muted-foreground italic text-center">
            * Cada página es una consulta a la fuente: si está limitada, te avisamos.
          </p>
        </div>
      )}
    </div>
  );
}

export default VacantesList;
