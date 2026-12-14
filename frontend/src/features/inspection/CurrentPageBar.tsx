// Working in the Runner browser by hand (Story 6.7): inspect the page as it is shown, and approve
// a site the browser was stopped from opening.
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { errorMessage } from '../../api/client'
import { approveOrigin, inspectionKeys, useBlockedOrigins } from '../../api/inspection'

interface CurrentPageBarProps {
  sessionId: string
  busy: boolean
  onInspect: () => void
}

export function CurrentPageBar({ sessionId, busy, onInspect }: CurrentPageBarProps) {
  const queryClient = useQueryClient()
  const blocked = useBlockedOrigins(sessionId)
  const approve = useMutation({
    mutationFn: (origin: string) => approveOrigin(sessionId, origin),
    onSuccess: (left) => queryClient.setQueryData(inspectionKeys.blocked(sessionId), left),
  })
  const origins = blocked.data?.origins ?? []

  return (
    <section className="current-page" aria-label="Current page">
      <div className="current-page-row">
        <button type="button" className="btn" onClick={onInspect} disabled={busy}>
          Inspect current page
        </button>
        <span className="muted">Reads the newest tab of the live browser as it is, without reloading it.</span>
      </div>
      {origins.map((origin) => (
        <div key={origin} className="current-page-row notice" role="alert">
          <span>
            The browser was stopped from opening <code>{origin}</code>, which is not approved.
          </span>
          <button type="button" className="btn btn-small" disabled={approve.isPending} onClick={() => approve.mutate(origin)}>
            Approve {origin}
          </button>
        </div>
      ))}
      {approve.isSuccess && (
        <p className="muted" role="status">
          Approved {approve.variables}. Repeat the navigation in the browser.
        </p>
      )}
      {approve.isError && (
        <p className="field-error" role="alert">
          {errorMessage(approve.error)}
        </p>
      )}
    </section>
  )
}
