// The page object's members: which Finding each one locates, with which locator, how often it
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
  members: Member[]
  /** The Inspection the code was generated from: candidates are only used when it is the shown one. */
  inspectionId: string
  live: ValidationRecord | null
  /** False for an older version: the locators are shown but can't be changed. */
  editable: boolean
  busy: boolean
  onSwap: (member: string, locator: Locator) => void
}

export function MembersTable({ members, inspectionId, live, editable, busy, onSwap }: MembersTableProps) {
  const inspection = useFindingLinks()
  if (members.length === 0) return <p className="muted">This page object has no members.</p>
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
            const finding =
              inspection.inspectionId === inspectionId
                ? inspection.findings.find((f) => f.finding_id === member.finding.finding_id)
                : undefined
            const candidates = rankLocators(finding?.locators ?? [])
            const current = candidates.findIndex((c) => identity(c) === identity(member))
            const expr = candidates[current]?.expr ?? `${member.strategy} ${JSON.stringify(member.args)}`
            const count = live?.counts?.find((c) => c.member === member.name)?.match_count
            return (
              <tr key={member.name}>
                <th scope="row">
                  <code>{member.name}</code>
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
                      disabled={busy || candidates.length === 0}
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
