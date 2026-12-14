// The live result of each page of the code, with a check of the browser's current tab per page.
import type { TestCodeVersion, ValidationRecord } from '../../api/types'

interface PageChecksProps {
  content: TestCodeVersion['content']
  live: ValidationRecord | null
  /** False for an older version: results are shown but nothing can be run. */
  actionable: boolean
  busy: boolean
  onVerifyCurrent: (inspectionId: string) => void
}

function pageStatus(live: ValidationRecord | null, inspectionId: string): string {
  if (!live) return 'not checked'
  // records written before results were kept per page are about the only page
  if (!live.pages) return live.passed ? 'passed' : 'failed'
  const result = live.pages.find((p) => p.inspection_id === inspectionId)
  if (!result) return 'not checked'
  const how = result.mode === 'current' ? 'on the current page' : 'by address'
  return `${result.passed ? 'passed' : 'failed'} (${how})`
}

export function PageChecks({ content, live, actionable, busy, onVerifyCurrent }: PageChecksProps) {
  return (
    <>
      <h4>Pages</h4>
      <ol className="code-pages" aria-label="Live check per page">
        {content.page_objects.map((page, index) => {
          const inspectionId = page.inspection_id ?? content.inspection_id
          return (
            <li key={inspectionId}>
              <span>
                <code>{page.class_name}</code> <span className="muted">{page.url}</span>:{' '}
                {pageStatus(live, inspectionId)}
              </span>
              {actionable && (
                <button
                  type="button"
                  className="btn btn-small"
                  disabled={busy}
                  aria-label={`Verify current page: page ${index + 1}`}
                  onClick={() => onVerifyCurrent(inspectionId)}
                >
                  Verify current page
                </button>
              )}
            </li>
          )
        })}
      </ol>
      {actionable && (
        <p className="muted">
          If loading an address doesn&apos;t show that page, go to it by hand in the browser, then use its Verify current
          page button.
        </p>
      )}
    </>
  )
}
