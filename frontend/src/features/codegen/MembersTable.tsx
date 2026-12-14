// The members of every page object: which Finding each one locates, with which locator, how often it
// matched (when observed and on the live page), and a choice among that Finding's candidates.
import type { LocatorCandidate, Member, ValidationRecord } from '../../api/types'
import { FindingLink } from '../assistant/ResponseSections'
import { useFindingLinks } from '../assistant/findingLinks'
import { rankLocators } from '../inspection/findingText'

type Locator = Pick<LocatorCandidate, 'strategy' | 'args'>

/** A locator's identity is (strategy, args); `expr` is display text only. */
function identity(locator: Locator): string {
  return JSON.stringify([locator.strategy, Object.entries(locator.args).sort(([a], [b]) => a.localeCompare(b))])
}

interface MembersTableProps {
  /** The members of every page, in page order. */
  members: Member[]
  live: ValidationRecord | null
  /** False for an older version: the locators are shown but can't be changed. */
  editable: boolean
  busy: boolean
  onSwap: (member: string, locator: Locator) => void
}

export function MembersTable({ members, live, editable, busy, onSwap }: MembersTableProps) {
  const links = useFindingLinks()
  if (members.length === 0) return <p className="muted">This code has no members.</p>

  /** The member's Finding, from the shown Inspection or from another page of the plan. */
  function findingOf({ finding }: Member) {
    const findings =
      finding.inspection_id === links.inspectionId
        ? links.findings
        : links.others?.find((o) => o.inspectionId === finding.inspection_id)?.findings
    return findings?.find((f) => f.finding_id === finding.finding_id)
  }

  return (
    <div className="members-scroll">
      <table className="members-table">
        <caption className="visually-hidden">Page object members and their locators</caption>
        <thead>
          <tr>
            <th scope="col">Member</th>
            <th scope="col">Finding</th>
            <th scope="col">Locator</th>
            <th scope="col">Stored matches</th>
            <th scope="col">Live matches</th>
            {editable && <th scope="col">Swap locator</th>}
          </tr>
        </thead>
        <tbody>
          {members.map((member) => {
            const candidates = rankLocators(findingOf(member)?.locators ?? [])
            const current = candidates.findIndex((c) => identity(c) === identity(member))
            const expr = candidates[current]?.expr ?? `${member.strategy} ${JSON.stringify(member.args)}`
            const count = live?.counts?.find((c) => c.member === member.name)?.match_count
            return (
              <tr key={member.name}>
                <th scope="row">
                  <code>{member.name}</code>
                  {member.broken && (
                    <span
                      className="badge member-broken"
                      title="A repair found no replacement: checks skip it and its tests fail until the plan is edited"
                    >
                      broken
                    </span>
                  )}
                  {member.repaired_from && !member.broken && (
                    <span className="badge member-repaired" title="Moved to the rescanned page by an applied repair">
                      repaired
                    </span>
                  )}
                </th>
                <td>
                  <FindingLink findingRef={member.finding} />
                </td>
                <td>
                  <code className="member-expr">{expr}</code>
                </td>
                <td>{candidates[current]?.match_count ?? '—'}</td>
                <td className={count !== undefined && count !== 1 ? 'member-bad' : undefined}>{count ?? '—'}</td>
                {editable && (
                  <td>
                    <select
                      aria-label={`Locator for ${member.name}`}
                      value={current}
                      disabled={busy || candidates.length === 0 || member.broken}
                      title={member.broken ? 'A broken member keeps its locator; edit the plan instead' : undefined}
                      onChange={(e) => {
                        const next = candidates[Number(e.target.value)]
                        if (next) onSwap(member.name, { strategy: next.strategy, args: next.args })
                      }}
                    >
                      {current < 0 && <option value={-1}>(current locator)</option>}
                      {candidates.map((c, index) => (
                        <option key={identity(c)} value={index}>
                          {c.expr} ({c.match_count} {c.match_count === 1 ? 'match' : 'matches'})
                        </option>
                      ))}
                    </select>
                  </td>
                )}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
