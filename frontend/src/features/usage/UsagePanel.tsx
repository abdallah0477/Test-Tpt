import { errorMessage } from '../../api/client'
import { usageExportUrl, useSessionUsage } from '../../api/usage'
import { Icon } from '../../shell/Icon'
import { averagePage, averageText, formatSeconds, formatTokens, plural } from './usageFormat'

/** Session model usage totals, the average model response time for the session and per page
 * (Story 9.3: fresh calls only, reused calls counted separately), and the "Export usage" download. */
export function UsagePanel({ sessionId }: { sessionId: string | null }) {
  const usage = useSessionUsage(sessionId)
  return (
    <section className="usage-panel" aria-labelledby="usage-title">
      <h2 id="usage-title" className="section-title">
        Model usage
      </h2>
      {sessionId === null ? (
        <p className="muted">No session yet.</p>
      ) : usage.isPending ? (
        <p className="muted">Loading...</p>
      ) : usage.isError ? (
        <p className="field-error">Could not load usage: {errorMessage(usage.error)}</p>
      ) : (
        <>
          <dl className="usage-stats" aria-label={`${plural(usage.data.total_calls, 'model call')}, ${plural(usage.data.responses.length, 'response')}`}>
            <div>
              <dt>Model calls</dt>
              <dd>{usage.data.total_calls}</dd>
            </div>
            <div>
              <dt>Tokens</dt>
              <dd>{formatTokens(usage.data.total_tokens)}</dd>
            </div>
            <div>
              <dt>Model time</dt>
              <dd>{formatSeconds(usage.data.total_response_ms)}</dd>
            </div>
            <div>
              <dt>Responses</dt>
              <dd>{usage.data.responses.length}</dd>
            </div>
          </dl>
          {usage.data.averages && (
            <div className="usage-averages">
              <h3>Average model response time</h3>
              <p>
                Session: <span className="usage-average">{averageText(usage.data.averages.session)}</span>
              </p>
              {usage.data.averages.pages.length > 0 && (
                <ul className="usage-pages" aria-label="Average per page">
                  {usage.data.averages.pages.map((page) => (
                    <li key={page.inspection_id ?? 'none'}>
                      <span className="usage-page-url">{averagePage(page)}</span>
                      <span className="usage-average">{averageText(page)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
          <a className="btn btn-small" href={usageExportUrl(sessionId)} download>
            <Icon name="download" /> Export usage
          </a>
        </>
      )}
    </section>
  )
}
