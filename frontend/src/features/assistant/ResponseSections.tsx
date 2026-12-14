import type { FindingRef, ResponseItem, ResponseSections as Sections } from '../../api/types'
import { SECTION_TITLES } from './assistantText'
import { findingName } from '../inspection/findingText'
import { resolveRef, splitFindingIds, useFindingLinks } from './findingLinks'

/** A Finding mention: a link-styled button when it resolves, plain text otherwise. */
export function FindingLink({ findingRef, label }: { findingRef: FindingRef; label?: string }) {
  const ctx = useFindingLinks()
  const resolved = resolveRef(ctx, findingRef)
  if (!resolved.finding) return <span className="finding-ref-plain">{label ?? findingRef.finding_id}</span>
  const where = resolved.page === null ? '' : ` (page ${resolved.page})`
  const text = label ?? `#${resolved.number} ${findingName(resolved.finding)}${where}`
  if (resolved.page !== null && !ctx.openElsewhere) return <span className="finding-ref-plain">{text}</span>
  return (
    <button
      type="button"
      className="finding-link"
      onClick={() =>
        resolved.page === null
          ? ctx.openFinding(findingRef.finding_id)
          : ctx.openElsewhere?.(findingRef.inspection_id, findingRef.finding_id)
      }
      aria-label={`Open finding ${resolved.number}: ${findingName(resolved.finding)}${where}`}
    >
      {text}
    </button>
  )
}

function ItemText({ item }: { item: ResponseItem }) {
  // Inline ids (e.g. "f_003") become links when exactly one of the item's refs has that id
  // (ids repeat across pages).
  const byId = new Map<string, FindingRef | null>()
  for (const ref of item.refs ?? []) byId.set(ref.finding_id, byId.has(ref.finding_id) ? null : ref)
  return (
    <>
      {splitFindingIds(item.text).map((part, index) => {
        const ref = byId.get(part)
        return ref ? <FindingLink key={index} findingRef={ref} label={part} /> : <span key={index}>{part}</span>
      })}
    </>
  )
}

/** Observed / Inferred meaning / Unverified / Next step; empty sections are omitted (FR-15). */
export function ResponseSectionsView({ sections }: { sections: Sections | undefined }) {
  const shown = SECTION_TITLES.filter(([key]) => (sections?.[key] ?? []).length > 0)
  if (shown.length === 0) return <p className="muted">The assistant returned no statements.</p>
  return (
    <>
      {shown.map(([key, title]) => (
        <section key={key} className={`response-section section-${key}`}>
          <h4>{title}</h4>
          <ul>
            {(sections?.[key] ?? []).map((item, index) => (
              <li key={index}>
                <ItemText item={item} />
                {(item.refs ?? []).length > 0 && (
                  <span className="item-refs">
                    {' '}
                    (
                    {(item.refs ?? []).map((ref, i) => (
                      <span key={`${ref.finding_id}-${i}`}>
                        {i > 0 && ', '}
                        <FindingLink findingRef={ref} />
                      </span>
                    ))}
                    )
                  </span>
                )}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </>
  )
}
