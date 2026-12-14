// The pages of a multi-page plan (Story 6.7): one Scope per Inspection, in order, the first
// being the start page.
import { useSessionInspections } from '../../api/session'
import type { Session } from '../../api/types'

interface PageListProps {
  session: Session
  /** The shown Inspection and its Scope. */
  inspectionId: string
  scopeIds: string[]
  saving: boolean
  onAdd: () => void
  onRemove: (inspectionId: string) => void
  onOpen?: (inspectionId: string) => void
}

export function PageList({ session, inspectionId, scopeIds, saving, onAdd, onRemove, onOpen }: PageListProps) {
  const pages = session.pages ?? []
  // only asked for once there is a list: it is what names the pages
  const history = useSessionInspections(pages.length > 0 ? session.session_id : null)
  const urlOf = (id: string) => history.data?.find((i) => i.inspection_id === id)?.requested_url ?? id

  const listed = pages.find((p) => p.inspection_id === inspectionId)
  const listedIds = (listed?.refs ?? []).map((r) => r.finding_id)
  const changed = !listed || listedIds.join(' ') !== scopeIds.join(' ')

  return (
    <section className="page-list" aria-labelledby="page-list-title">
      <div className="scope-head">
        <h2 id="page-list-title" className="section-title">
          Pages of the plan
        </h2>
        <button type="button" className="btn btn-small" onClick={onAdd} disabled={saving || scopeIds.length === 0 || !changed}>
          {listed ? 'Update this page' : 'Add page to plan'}
        </button>
      </div>
      {pages.length === 0 ? (
        <p className="muted">
          To test a workflow across pages, add each page with its Scope. Without a list, the plan uses the current Scope.
        </p>
      ) : (
        <ol className="page-items">
          {pages.map((page, index) => {
            const id = page.inspection_id ?? ''
            const count = (page.refs ?? []).length
            return (
              <li key={id} className="page-item" aria-current={id === inspectionId ? 'page' : undefined}>
                <button type="button" className="row-select" onClick={() => onOpen?.(id)}>
                  {urlOf(id)}
                </button>
                <span className="muted">
                  {index === 0 ? 'start page, ' : ''}
                  {count} {count === 1 ? 'element' : 'elements'}
                </span>
                <button
                  type="button"
                  className="btn btn-small"
                  onClick={() => onRemove(id)}
                  disabled={saving}
                  aria-label={`Remove page ${index + 1} from the plan`}
                >
                  Remove
                </button>
              </li>
            )
          })}
        </ol>
      )}
      {pages.length > 0 && !listed && <p className="muted">The page shown here is not part of the plan.</p>}
    </section>
  )
}
