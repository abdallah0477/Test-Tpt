// Code panel (Story 6.6), directly below the Test plan panel: generate -> clarify (in the plan
// panel) -> validate -> verify on page -> swap locators -> approve (G2). The code itself is
// read-only, and only the latest version can be acted on. Live results are shown per page: a page
// that loading its address doesn't reproduce is opened by hand and verified as the current page.
// The Maintenance panel (Story 8.6) follows, for the latest version, then the Run panel (Story 7.5)
// for the version shown here. Findings of the code's own pages resolve too: a repaired version's
// members point at the rescans, which are not pages of the plan. "History" opens the code's versions
// in place (Story 9.4).
import { useRef, useState } from 'react'
import type { TestPlanVersion, ValidationProblem, ValidationRecord } from '../../api/types'
import { AssistantProgress } from '../assistant/AssistantProgress'
import { FindingLinks } from '../assistant/findingLinks'
import { useLinkedPages } from '../assistant/useLinkedPages'
import { MaintenancePanel } from '../maintenance/MaintenancePanel'
import { RunPanel, type RunPanelProps } from '../execution/RunPanel'
import { HistoryPanel } from '../versions/HistoryPanel'
import { CodeFiles, type LineFocus } from './CodeFiles'
import { MembersTable } from './MembersTable'
import { PageChecks } from './PageChecks'
import { useCode } from './useCode'

function checkStatus(record: ValidationRecord | null): string {
  if (!record) return 'not run'
  if (record.passed) return 'passed'
  const count = (record.problems ?? []).length
  return `failed (${count} ${count === 1 ? 'problem' : 'problems'})`
}

interface CodePanelProps {
  tpId: string
  /** The latest plan version: code is only generated from it, once it has G1. */
  plan: TestPlanVersion
  /** Starts the plan's clarification; false when nothing is left to ask about. */
  startClarify: () => boolean
  planEditing?: RunPanelProps['planEditing']
  onEditPlan?: RunPanelProps['onEditPlan']
}

export function CodePanel({ tpId, plan, startClarify, planEditing, onEditPlan }: CodePanelProps) {
  const code = useCode(tpId, plan.version, startClarify)
  const [expanded, setExpanded] = useState(false)
  const [activePath, setActivePath] = useState<string | null>(null)
  const [focus, setFocus] = useState<(LineFocus & { version: number }) | null>(null)
  const [historyOpen, setHistoryOpen] = useState(false) // Story 9.4
  const panelRef = useRef<HTMLElement>(null)

  const shown = code.shown
  const links = useLinkedPages(
    (shown?.content.page_objects ?? []).flatMap((page, index) => [
      { inspectionId: page.inspection_id ?? shown!.content.inspection_id, page: index + 1 },
      // a broken member may still cite the Inspection the page had before the repair
      ...(page.members ?? []).map((m) => ({ inspectionId: m.finding.inspection_id, page: index + 1 })),
    ]),
  )
  const staticRecord = code.records?.static ?? null
  const liveRecord = code.records?.live ?? null
  const problems = [
    ...(staticRecord?.problems ?? []).map((problem) => ({ kind: 'Static', problem })),
    ...(liveRecord?.problems ?? []).map((problem) => ({ kind: 'Live', problem })),
  ]
  const passed = [staticRecord, liveRecord].every((r) => r?.passed && r.content_sha256 === shown?.content_sha256)

  function openProblem(problem: ValidationProblem) {
    if (!shown || !problem.file) return
    setActivePath(problem.file)
    setFocus({ path: problem.file, line: problem.line ?? null, version: shown.version })
  }

  function openVersion(version: number) {
    code.setViewedVersion(version)
    panelRef.current?.scrollIntoView?.({ block: 'start' })
  }

  return (
    <FindingLinks.Provider value={links}>
      <section
        className={expanded ? 'code-panel code-panel-expanded' : 'code-panel'}
        aria-labelledby="code-panel-title"
        ref={panelRef}
      >
        <div className="test-plan-head">
          <h2 id="code-panel-title" className="section-title">
            Code
          </h2>
          {code.latest && code.latest.versions.length > 1 && (
            <label className="test-plan-version-picker">
              Code version
              <select
                value={code.viewedVersion ?? ''}
                onChange={(e) => code.setViewedVersion(Number(e.target.value))}
                disabled={code.busy}
              >
                {code.latest.versions.map((v) => (
                  <option key={v} value={v}>
                    v{v}
                    {v === code.latest?.version ? ' (latest)' : ''}
                  </option>
                ))}
              </select>
            </label>
          )}
          {code.latest && (
            <button
              type="button"
              className="btn btn-small"
              aria-expanded={historyOpen}
              onClick={() => setHistoryOpen(!historyOpen)}
            >
              History
            </button>
          )}
          {shown && (
            <button type="button" className="btn btn-small" aria-pressed={expanded} onClick={() => setExpanded(!expanded)}>
              Expand
            </button>
          )}
          <button
            type="button"
            className={shown ? 'btn' : 'btn btn-primary'}
            disabled={!plan.approved || code.busy}
            onClick={code.generate}
          >
            {code.generating ? 'Generating…' : 'Generate code'}
          </button>
        </div>

        {historyOpen && code.latest && (
          <HistoryPanel
            kind="test_code"
            id={code.latest.code_id}
            refreshKey={`${code.latest.version}:${code.latest.approved}`}
            onRestored={() => code.reload()}
            onConflict={() => void code.reload()}
          />
        )}

        {!plan.approved && (
          <p className="muted">Approve version {plan.version} of the test plan (G1) to generate code from it.</p>
        )}
        {code.message && (
          <p className="field-error plan-error" role="alert">
            {code.message}
          </p>
        )}
        {code.notice && (
          <p className="muted" role="status">
            {code.notice}
          </p>
        )}

        {shown && (
          <>
            {!code.isLatest && (
              <p className="notice" role="note">
                Viewing code version {shown.version} of {code.latest?.version}. Older versions are read-only.
              </p>
            )}
            {shown.content.plan_version < plan.version && (
              <p className="notice" role="note">
                This code was generated from plan version {shown.content.plan_version}; the latest plan is version{' '}
                {plan.version}.
              </p>
            )}

            <CodeFiles
              files={shown.files}
              activePath={activePath}
              onSelect={setActivePath}
              focus={focus?.version === shown.version ? focus : null}
            />

            <h3>Members</h3>
            <MembersTable
              members={shown.content.page_objects.flatMap((page) => page.members ?? [])}
              live={liveRecord}
              editable={code.isLatest}
              busy={code.busy}
              onSwap={(member, locator) => code.swap(shown, member, locator)}
            />

            {(shown.warnings ?? []).length > 0 && (
              <>
                <h3>Warnings</h3>
                <ul className="code-warnings">
                  {(shown.warnings ?? []).map((w) => (
                    <li key={`${w.code}-${w.member}`}>
                      <code>{w.member}</code>: {w.message} ({w.code})
                    </li>
                  ))}
                </ul>
              </>
            )}

            <h3>Checks</h3>
            <ul className="code-checks">
              <li>Static check: {checkStatus(staticRecord)}</li>
              <li>Live check: {checkStatus(liveRecord)}</li>
              {liveRecord?.browser_ms != null && <li>Browser time: {(liveRecord.browser_ms / 1000).toFixed(1)} s</li>}
            </ul>

            <PageChecks
              content={shown.content}
              live={liveRecord}
              actionable={code.isLatest}
              busy={code.busy}
              onVerifyCurrent={(inspectionId) => code.verify(shown, inspectionId)}
            />

            {code.verifyVersion === shown.version && <AssistantProgress job={code.events} />}

            {problems.length > 0 && (
              <ul className="code-problems" aria-label="Problems">
                {problems.map(({ kind, problem }, index) => {
                  const where = problem.file ? `${problem.file}${problem.line ? `:${problem.line}` : ''} ` : ''
                  const text = `${kind}: ${where}${problem.message} (${problem.rule})`
                  return (
                    <li key={index}>
                      {problem.file ? (
                        <button type="button" className="finding-link code-problem" onClick={() => openProblem(problem)}>
                          {text}
                        </button>
                      ) : (
                        <span>{text}</span>
                      )}
                    </li>
                  )
                })}
              </ul>
            )}

            {code.isLatest && (
              <div className="test-plan-actions goal-actions">
                <button type="button" className="btn" disabled={code.busy} onClick={() => code.validate(shown)}>
                  {code.validating ? 'Validating…' : 'Validate'}
                </button>
                <button type="button" className="btn" disabled={code.busy} onClick={() => code.verify(shown)}>
                  {code.verifying ? 'Verifying…' : 'Verify on page'}
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={code.busy || !passed || shown.approved}
                  onClick={() => code.approve(shown)}
                >
                  Approve (G2)
                </button>
              </div>
            )}

            {shown.approved && (
              <p className="banner banner-complete" role="status">
                Code version {shown.version} approved (G2)
              </p>
            )}
          </>
        )}
      </section>
      {code.latest && (
        <MaintenancePanel
          key={`${code.latest.code_id}:${code.latest.version}`}
          code={code.latest}
          onApplied={() => void code.reload()}
          onOpenVersion={openVersion}
        />
      )}
      {shown && (
        <RunPanel
          plan={plan}
          code={shown}
          versions={code.latest?.versions ?? []}
          checksPassed={passed}
          planEditing={planEditing}
          onEditPlan={onEditPlan}
        />
      )}
    </FindingLinks.Provider>
  )
}
