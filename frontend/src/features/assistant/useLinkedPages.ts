// Extends the FindingLinks context with more stored Inspections, so references to them resolve too:
// the code's pages once a repair moved them to new Inspections, and a repair's rescans (Story 8.6).
import { useQueries } from '@tanstack/react-query'
import { apiGet } from '../../api/client'
import { inspectionKeys } from '../../api/inspection'
import type { Inspection } from '../../api/types'
import { useFindingLinks, type FindingLinkContext } from './findingLinks'

export interface LinkedPage {
  inspectionId: string
  /** The page number shown next to its Findings (1 = start page). */
  page: number
}

/** The surrounding context plus `pages` that it does not already know. */
export function useLinkedPages(pages: LinkedPage[]): FindingLinkContext {
  const links = useFindingLinks()
  const known = new Set([links.inspectionId, ...(links.others ?? []).map((o) => o.inspectionId)])
  const missing = pages.filter(
    (p, index) => !known.has(p.inspectionId) && pages.findIndex((q) => q.inspectionId === p.inspectionId) === index,
  )
  const queries = useQueries({
    queries: missing.map((p) => ({
      queryKey: inspectionKeys.one(p.inspectionId),
      queryFn: () => apiGet<Inspection>(`/inspection/${p.inspectionId}`),
      staleTime: Infinity, // a stored Inspection never changes
    })),
  })
  const added = queries.flatMap(({ data }, index) =>
    data ? [{ inspectionId: data.inspection_id, page: missing[index].page, findings: data.findings ?? [] }] : [],
  )
  if (added.length === 0) return links
  return { ...links, others: [...(links.others ?? []), ...added] }
}
