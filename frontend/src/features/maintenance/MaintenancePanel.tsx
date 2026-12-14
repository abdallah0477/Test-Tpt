// Maintenance panel (Story 8.6), below the Code panel, for the code's latest version: rescan its pages
// (the start page by address, further pages from the live browser once the tester got there by hand),
// compare, review the members by status with evidence and explanations, answer ambiguity questions,
// and approve the repair (G5). The new code version is then checked, verified and run with the Code
// and Run panels' usual controls. Nothing here opens the rescans, so the workspace keeps showing the
// plan and code being repaired.
import type { RepairApplied, RepairMember, RepairVersion, TestCodeVersion } from '../../api/types'
import { AssistantProgress } from '../assistant/AssistantProgress'
import { FindingLink } from '../assistant/ResponseSections'
import { FindingLinks } from '../assistant/findingLinks'
import { useLinkedPages } from '../assistant/useLinkedPages'
import { RepairMemberCard } from './RepairMemberCard'
import {
  STATUS_ORDER,
  STATUS_TITLE,
  caseNames,
  isOpenQuestion,
  memberKey,
  plannedChanges,
} from './repairText'
import { useRepair, useRescan } from './useMaintenance'

const REASON_TEXT = {
  goto: 'opens an address that moved',
  url_contains: 'checks an address that moved',
  broken_member: 'uses a member with no replacement',
} as const

interface MaintenancePanelProps {
  /** The code's latest version: only it can be compared and repaired. */
  code: TestCodeVersion
  /** Re-reads the code once a repair appended a version. */
  onApplied: (applied: RepairApplied) => void
  /** Shows a code version in the Code panel above. */
  onOpenVersion: (version: number) => void
}

export function MaintenancePanel({ code, onApplied, onOpenVersion }: MaintenancePanelProps) {
  const repairs = useRepair(code, onApplied)
  const rescan = useRescan(code, (repair) => {
    const flagged = (repair.content.members ?? []).filter((m) => m.status === 'changed' || m.status === 'ambiguous')
    if (flagged.some((m) => !repair.explanations?.[memberKey(m)])) repairs.explain(repair.repair_id)
  })
  const repair = repairs.repair
  const links = useLinkedPages(
    (repair?.content.pages ?? []).map((p, index) => ({ inspectionId: p.inspection_id, page: index + 1 })),
  )

  return (
    <FindingLinks.Provider value={links}>
      <section className="maintenance-panel" aria-labelledby="maintenance-panel-title">
        <h2 id="maintenance-panel-title" className="section-title">
          Maintenance
        </h2>
        <p className="muted">
          When the site changed, rescan the pages of code version {code.version}, review what moved and approve a repair.
          Only where the page objects point changes; steps and checks never do.
        </p>

        <RescanSteps rescan={rescan} />

        {repairs.loadError && (
          <p className="field-error plan-error" role="alert">
            {repairs.loadError}
          </p>
        )}
        {repairs.message && (
          <p className="field-error plan-error" role="alert">
            {repairs.message}
          </p>
        )}
        {repair && <RepairView code={code} repair={repair} repairs={repairs} onOpenVersion={onOpenVersion} />}
      </section>
    </FindingLinks.Provider>
  )
}

// ---------------------------------------------------------------- rescan

function RescanSteps({ rescan }: { rescan: ReturnType<typeof useRescan> }) {
  const [start, ...further] = rescan.pages
  const startDone = rescan.rescans[start.sourceId]
  return (
    <div className="maintenance-rescan">
      <h3>Rescan</h3>
      <ol className="maintenance-steps">
        <li>
          <label className="maintenance-url">
            Start page address
            <input
              type="url"
              value={rescan.startUrl}
              disabled={rescan.busy}
              onChange={(e) => rescan.setStartUrl(e.target.value)}
            />
          </label>
          <button
            type="button"
            className="btn btn-small"
            disabled={rescan.busy || !rescan.startUrl.trim()}
            onClick={() => rescan.rescan(start.sourceId)}
          >
            Rescan start page
          </button>
          <RescanState done={startDone} scanning={rescan.scanningId === start.sourceId} rescan={rescan} />
        </li>
        {further.map((page, index) => (
          <li key={page.sourceId}>
            <p>
              Page {index + 2}, <code>{page.className}</code> <span className="muted">(was {page.url})</span>: go to it by
              hand in the live browser, then rescan it.
            </p>
            <button
              type="button"
              className="btn btn-small"
              disabled={rescan.busy || !startDone}
              aria-label={`Rescan the page in the browser now: page ${index + 2}`}
              onClick={() => rescan.rescan(page.sourceId)}
            >
              Rescan the page in the browser now
            </button>
            <RescanState
              done={rescan.rescans[page.sourceId]}
              scanning={rescan.scanningId === page.sourceId}
              rescan={rescan}
            />
          </li>
        ))}
      </ol>
      {rescan.error && (
        <p className="field-error plan-error" role="alert">
          {rescan.error}
        </p>
      )}
      <div className="test-plan-actions goal-actions">
        <button
          type="button"
          className="btn btn-primary"
          disabled={rescan.busy || !rescan.allRescanned}
          onClick={rescan.compare}
        >
          {rescan.comparing ? 'Comparing…' : 'Compare'}
        </button>
      </div>
      {!rescan.allRescanned && <p className="muted">Compare once every page has a rescan.</p>}
    </div>
  )
}

function RescanState({
  done,
  scanning,
  rescan,
}: {
  done: string | undefined
  scanning: boolean
  rescan: ReturnType<typeof useRescan>
}) {
  if (scanning) return <AssistantProgress job={rescan.events} label="Rescan progress" />
  if (done) return <p className="muted">Rescanned: {done}</p>
  return null
}

// ---------------------------------------------------------------- the repair

interface RepairViewProps {
  code: TestCodeVersion
  repair: RepairVersion
  repairs: ReturnType<typeof useRepair>
  onOpenVersion: (version: number) => void
}

function RepairView({ code, repair, repairs, onOpenVersion }: RepairViewProps) {
  const members = repair.content.members ?? []
  const applied = repair.applied ?? null
  const editable = applied === null
  const stale = applied === null && repair.content.code_version !== code.version
  const open = members.filter(isOpenQuestion)
  const flags = repair.content.flags ?? []
  const unrepaired = repair.unrepaired ?? []
  const flagged = members.filter((m) => m.status === 'changed' || m.status === 'ambiguous')
  const unexplained = flagged.filter((m) => {
    const e = repair.explanations?.[memberKey(m)]
    return !e || e.status === 'unavailable'
  })
  const explaining = repairs.explainingId === repair.repair_id
  const newElements = repair.content.new_elements ?? []
  const changes = plannedChanges(repair)

  function card(member: RepairMember) {
    return (
      <RepairMemberCard
        key={`${memberKey(member)}:${repair.version}`}
        member={member}
        explanation={repair.explanations?.[memberKey(member)]}
        usage={repairs.usage}
        affected={caseNames(code, member.affected ?? [])}
        editable={editable}
        busy={repairs.busy}
        onAnswer={(name, choice) => repairs.answer(repair, name, choice)}
      />
    )
  }

  return (
    <div className="maintenance-repair">
      <h3>
        Comparison of code version {repair.content.code_version}{' '}
        <span className="muted">
          (repair {repair.repair_id}, version {repair.version})
        </span>
      </h3>
      <ul className="maintenance-pages">
        {repair.content.pages.map((p) => (
          <li key={p.inspection_id}>
            <code>{p.class_name}</code>: {p.old_url}
            {p.new_url !== p.old_url && <> → {p.new_url}</>} <span className="muted">(rescan {p.inspection_id})</span>
          </li>
        ))}
      </ul>
      {stale && (
        <p className="notice" role="note">
          The code moved to version {code.version} since this comparison. Compare again: rescan the pages above.
        </p>
      )}

      {flagged.length > 0 && editable && (
        <div className="test-plan-actions goal-actions">
          <button
            type="button"
            className="btn btn-small"
            disabled={explaining || unexplained.length === 0}
            onClick={() => repairs.explain(repair.repair_id)}
          >
            {explaining ? 'Explaining…' : 'Explain changes'}
          </button>
          {unexplained.length === 0 && <span className="muted">Every flagged member has an explanation.</span>}
        </div>
      )}
      {repairs.explainingId === repair.repair_id && (
        <AssistantProgress job={repairs.explainEvents} label="Explanation progress" />
      )}

      {STATUS_ORDER.map((status) => {
        const group = members.filter((m) => m.status === status)
        if (group.length === 0) return null
        return (
          <section key={status} className="repair-group" aria-label={`${STATUS_TITLE[status]} members`}>
            <h4>
              {STATUS_TITLE[status]} ({group.length})
            </h4>
            {status === 'unchanged' ? (
              <ul className="repair-unchanged">
                {group.map((m) => (
                  <li key={memberKey(m)}>
                    <code>{memberKey(m)}</code> <code className="member-expr">{m.old_locator.expr}</code>
                  </li>
                ))}
              </ul>
            ) : (
              <ul className="repair-members">{group.map(card)}</ul>
            )}
          </section>
        )
      })}
      {members.length === 0 && <p className="muted">This code has no members to compare.</p>}

      {newElements.length > 0 && (
        <section className="repair-group" aria-label="New elements">
          <h4>New elements ({newElements.length})</h4>
          <ul className="repair-new">
            {newElements.map((ref) => (
              <li key={`${ref.inspection_id}/${ref.finding_id}`}>
                <FindingLink findingRef={ref} />
              </li>
            ))}
          </ul>
        </section>
      )}

      <StaysAffected code={code} unrepaired={unrepaired} flags={flags} applied={applied} />

      {applied ? (
        <AppliedView code={code} applied={applied} onOpenVersion={onOpenVersion} />
      ) : (
        <section className="repair-approve" aria-label="Approve repair">
          <h4>Approve repair (G5)</h4>
          {changes.length > 0 ? (
            <>
              <p>Approving version {repair.version} of this repair writes a new code version that changes:</p>
              <ul className="repair-changes">
                {changes.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </>
          ) : (
            <p className="muted">Nothing would change: every member and address is the same.</p>
          )}
          <p className="muted">Steps and checks stay exactly as they are.</p>
          {open.length > 0 && (
            <p className="notice" role="note">
              Answer or skip {open.length === 1 ? 'the open question' : `the ${open.length} open questions`} first:{' '}
              {open.map(memberKey).join(', ')}.
            </p>
          )}
          <button
            type="button"
            className="btn btn-primary"
            disabled={repairs.busy || open.length > 0}
            onClick={() => repairs.approve(repair)}
          >
            {repairs.approving ? 'Approving…' : 'Approve repair (G5)'}
          </button>
        </section>
      )}
    </div>
  )
}

function StaysAffected({
  code,
  unrepaired,
  flags,
  applied,
}: {
  code: TestCodeVersion
  unrepaired: NonNullable<RepairVersion['unrepaired']>
  flags: NonNullable<RepairVersion['content']['flags']>
  applied: RepairApplied | null
}) {
  if (unrepaired.length === 0 && flags.length === 0) return null
  return (
    <section className="repair-group" aria-label="Still affected">
      <h4>{applied ? 'Not repaired' : 'Stays affected after approval'}</h4>
      {unrepaired.length > 0 && (
        <ul className="repair-unrepaired">
          {unrepaired.map((u) => (
            <li key={u.member}>
              <code>{u.member}</code> ({STATUS_TITLE[u.status].toLowerCase()}
              {u.answer === 'none' ? ', answered none' : u.answer === 'skip' ? ', skipped' : ''}) stays on its old element
              and is marked broken. Affected tests: {caseNames(code, u.affected).join(', ') || 'none'}
            </li>
          ))}
        </ul>
      )}
      {flags.length > 0 && (
        <ul className="repair-flags">
          {flags.map((f) => (
            <li key={`${f.tc_id}-${f.kind}-${f.value}`}>
              {caseNames(code, [f.tc_id])[0]}: its {f.kind === 'goto' ? 'step opens' : 'check expects'}{' '}
              <code>{f.value}</code>, but {f.old_url} moved to {f.new_url}. Needs a plan edit.
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function AppliedView({
  code,
  applied,
  onOpenVersion,
}: {
  code: TestCodeVersion
  applied: RepairApplied
  onOpenVersion: (version: number) => void
}) {
  const needs = applied.needs_plan_edit ?? []
  return (
    <section className="repair-approve" aria-label="Applied repair">
      <p className="banner banner-complete" role="status">
        Repair version {applied.repair_version} approved (G5) and applied as code version {applied.code.version}.
      </p>
      <p>
        <button type="button" className="finding-link" onClick={() => onOpenVersion(applied.code.version)}>
          Open code version {applied.code.version}
        </button>{' '}
        in the Code panel: validate it and verify it on the new pages, then approve it to run (G3) in the Run panel.
      </p>
      {needs.length > 0 && (
        <>
          <p>Needs a plan edit:</p>
          <ul className="repair-flags">
            {needs.map((n) => (
              <li key={`${n.tc_id}-${n.reason}-${n.detail}`}>
                {caseNames(code, [n.tc_id])[0]} {REASON_TEXT[n.reason]} (<code>{n.detail}</code>)
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}
