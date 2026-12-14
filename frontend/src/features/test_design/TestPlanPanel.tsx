// Test plan panel (Story 5.5): generate -> view/version-picker -> edit -> clarify -> approve.
// Reuses useJobEvents (via useTestPlanJob) for generate/clarify, FindingLink for every Finding
// reference, and UsagePanel as-is (mounted elsewhere in the side area; it already covers
// test_design model calls). Editing, clarifying and approving only ever act on the latest version.
// With a page list the panel shows the plan of exactly those pages (Story 6.7).
// The Code panel (Story 6.6) is rendered directly below, for the plan shown here, and the Run panel
// (Story 7.5) below that. "History" opens the plan's versions in place (Story 9.4).
import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { apiGet } from '../../api/client'
import { inspectionKeys } from '../../api/inspection'
import { listPlans, startClarify, startPlan } from '../../api/testDesign'
import type {
  EditTestCase,
  Inspection,
  PlanClarificationTurn,
  Session,
  TestCase,
  TestPlanVersion,
} from '../../api/types'
import { AssistantProgress } from '../assistant/AssistantProgress'
import { FindingLinks, useFindingLinks } from '../assistant/findingLinks'
import { CodePanel } from '../codegen/CodePanel'
import { findingName, findingType } from '../inspection/findingText'
import { HistoryPanel } from '../versions/HistoryPanel'
import { PlanClarificationPanel } from './PlanClarificationPanel'
import { TestCaseCard, type ElementOption } from './TestCaseCard'
import { useTestPlanJob } from './useTestPlanJob'
import { useTestPlanEditing } from './useTestPlanEditing'

/** A vN `TestCase` as an `EditTestCase` draft: citing `tc_id` keeps its identity across the edit. */
function draftOf(tc: TestCase): EditTestCase {
  return {
    tc_id: tc.tc_id,
    title: tc.title,
    purpose: tc.purpose,
    preconditions: tc.preconditions ?? [],
    steps: tc.steps,
    expected: tc.expected,
  }
}

interface TestPlanPanelProps {
  session: Session | null
  inspectionId: string
  scopeCount: number
  /** The plan to show first, when the tester came here from a link in it. */
  initialPlanId?: string
  onOpenInspection?: (inspectionId: string, next: { findingId: string; tpId?: string }) => void
}

/** Test plan panel: next to the Scope panel, in the Inspection workspace's side area. */
export function TestPlanPanel({
  session,
  inspectionId,
  scopeCount,
  initialPlanId,
  onOpenInspection,
}: TestPlanPanelProps) {
  const queryClient = useQueryClient()
  const sessionId = session?.session_id ?? null
  const pageIds = (session?.pages ?? []).map((p) => p.inspection_id ?? '')
  const pagesKey = pageIds.join(' ')
  // The plan the tester opened, and the edit draft, both only as long as they still apply.
  const [opened, setOpened] = useState(initialPlanId ? { pagesKey, tpId: initialPlanId } : null)
  const [draft, setDraft] = useState<{ tpId: string; cases: EditTestCase[] } | null>(null)
  // the plan whose History view is open (Story 9.4)
  const [historyOf, setHistoryOf] = useState<string | null>(null)

  const plansQuery = useQuery({
    queryKey: ['testPlans', sessionId],
    queryFn: () => listPlans(sessionId!),
    enabled: sessionId !== null,
  })
  // Default to the most recently created plan of the listed pages (or, without a list, one that
  // includes this Inspection), until the tester opens another.
  const applicable = (plansQuery.data ?? []).filter((p) => {
    const ids = [p.inspection_id, ...(p.more_inspection_ids ?? [])]
    return pageIds.length > 0 ? ids.join(' ') === pagesKey : ids.includes(inspectionId)
  })
  const defaultTpId = applicable.length > 0 ? applicable[applicable.length - 1].tp_id : null
  const activeTpId = opened?.pagesKey === pagesKey ? opened.tpId : defaultTpId

  const editing = useTestPlanEditing(activeTpId)
  const draftCases = draft !== null && draft.tpId === activeTpId ? draft.cases : null
  const editMode = draftCases !== null
  const historyOpen = historyOf !== null && historyOf === activeTpId && !editMode
  const canGenerate = pageIds.length > 0 || scopeCount > 0

  // Findings of the plan's other pages, so its references to them resolve and can switch page.
  const links = useFindingLinks()
  const content = editing.shown?.content
  const planPages = content ? [content.inspection_id, ...(content.more_inspection_ids ?? [])] : []
  const otherPages = useQueries({
    queries: planPages
      .filter((id) => id !== inspectionId)
      .map((id) => ({
        queryKey: inspectionKeys.one(id),
        queryFn: () => apiGet<Inspection>(`/inspection/${id}`),
        staleTime: Infinity,
      })),
  })
  const others = otherPages.flatMap(({ data }) =>
    data ? [{ inspectionId: data.inspection_id, page: planPages.indexOf(data.inspection_id) + 1, findings: data.findings ?? [] }] : [],
  )

  // What the editor can target: every Finding of the plan's pages, numbered as in that page's table.
  const elements: ElementOption[] = planPages.flatMap((id, page) => {
    const other = others.find((o) => o.inspectionId === id)
    const findings = id === links.inspectionId ? links.findings : (other?.findings ?? [])
    const where = planPages.length > 1 ? `, page ${page + 1}` : ''
    return findings.map((finding, i) => ({
      ref: { inspection_id: id, finding_id: finding.finding_id },
      label: `#${i + 1} ${findingName(finding)} (${findingType(finding)})${where}`,
      startPage: page === 0,
    }))
  })
  const panelRef = useRef<HTMLElement>(null)

  const generateJob = useTestPlanJob(async (data) => {
    setOpened({ pagesKey, tpId: data.result_id })
    setDraft(null)
    if (sessionId) void queryClient.invalidateQueries({ queryKey: ['testPlans', sessionId] })
  })

  const clarifyJob = useTestPlanJob(async (data) => {
    if (!activeTpId) return
    // a not-renderable question is already stored; an assumption's response still has to be
    if (data.result_kind === 'clarification_turn') editing.reloadTurns()
    else await editing.addTurn(data.result_id)
  })

  const busy = editing.saving || editing.answering || editing.skipping || editing.approving
  const clarifiable = editing.openAssumptionCount + editing.openUnrenderableCount > 0

  function clarify() {
    if (activeTpId) void clarifyJob.start(() => startClarify(activeTpId))
  }

  /** The Code panel's answer to `not_renderable`: ask about the check here, in the plan panel. */
  function clarifyForCode(): boolean {
    if (!clarifiable) return false
    clarify()
    return true
  }

  function startEdit() {
    if (!editing.shown || !activeTpId) return
    setDraft({ tpId: activeTpId, cases: editing.shown.content.cases.map(draftOf) })
    editing.clearMessage()
  }

  /** "Edit" on a proposal, once accepted: the editor, on the version accepting saved. */
  function editAccepted(accepted: TestPlanVersion) {
    editing.setViewedVersion(null)
    setDraft({ tpId: accepted.tp_id, cases: accepted.content.cases.map(draftOf) })
    editing.clearMessage()
    panelRef.current?.scrollIntoView?.({ block: 'start' })
  }

  function cancelEdit() {
    setDraft(null)
    editing.clearMessage()
  }

  async function saveEdit() {
    if (!draftCases) return
    try {
      await editing.saveEdit({ cases: draftCases })
      setDraft(null)
    } catch {
      // editing.message already carries the error
    }
  }

  function patchCase(tcId: string, next: EditTestCase) {
    setDraft((d) => (d ? { ...d, cases: d.cases.map((c) => (c.tc_id === tcId ? next : c)) } : d))
  }

  async function answerTurn(turn: PlanClarificationTurn, text: string) {
    try {
      await editing.answerTurn(turn.clr_id, text)
    } catch {
      // editing.message already carries the error
    }
  }

  async function skipTurn(turn: PlanClarificationTurn) {
    try {
      await editing.skipTurn(turn.clr_id)
    } catch {
      // editing.message already carries the error
    }
  }

  const shown = editing.shown
  const approvalTarget = editing.approval?.target
  const approvedAt =
    shown !== null && approvalTarget !== undefined && 'version' in approvalTarget && approvalTarget.version === shown.version
      ? editing.approval?.approved_at
      : undefined

  return (
    <FindingLinks.Provider
      value={{
        ...links,
        others,
        // switching page would drop an unsaved edit, so the links wait until it is saved or cancelled
        openElsewhere:
          onOpenInspection && !editMode
            ? (id, findingId) => onOpenInspection(id, { findingId, tpId: activeTpId ?? undefined })
            : undefined,
      }}
    >
      <section className="test-plan-panel" aria-labelledby="test-plan-title" ref={panelRef}>
        <div className="test-plan-head">
          <h2 id="test-plan-title" className="section-title">
            Test plan
          </h2>
          {editing.versions.length > 1 && (
            <label className="test-plan-version-picker">
              Version
              <select
                value={editing.viewedVersion ?? ''}
                onChange={(e) => editing.setViewedVersion(Number(e.target.value))}
                disabled={editMode}
              >
                {editing.versions.map((v) => (
                  <option key={v} value={v}>
                    v{v}
                    {v === editing.latestVersion ? ' (latest)' : ''}
                  </option>
                ))}
              </select>
            </label>
          )}
          {activeTpId !== null && editing.latest && (
            <button
              type="button"
              className="btn btn-small"
              aria-expanded={historyOpen}
              disabled={editMode}
              onClick={() => setHistoryOf(historyOpen ? null : activeTpId)}
            >
              History
            </button>
          )}
          {activeTpId === null && (
            <button
              type="button"
              className="btn btn-primary"
              disabled={!sessionId || !canGenerate || generateJob.running}
              onClick={() => sessionId && generateJob.start(() => startPlan(sessionId))}
            >
              Generate test plan
            </button>
          )}
        </div>

        {historyOpen && activeTpId !== null && editing.latest && (
          <HistoryPanel
            kind="test_plan"
            id={activeTpId}
            refreshKey={`${editing.latest.version}:${editing.latest.approved}`}
            onRestored={() => {
              if (sessionId) void queryClient.invalidateQueries({ queryKey: ['testPlans', sessionId] })
              return editing.reload()
            }}
            onConflict={() => void editing.reload()}
          />
        )}

        <AssistantProgress job={generateJob.events} />
        {(generateJob.error || clarifyJob.error || editing.message || editing.loadError) && (
          <p className="field-error plan-error" role="alert">
            {generateJob.error ?? clarifyJob.error ?? editing.message ?? editing.loadError}
          </p>
        )}

        {activeTpId === null && !canGenerate && <p className="muted">Select Findings into the Scope to design a test plan.</p>}
        {activeTpId === null && pageIds.length > 0 && (
          <p className="muted">
            The plan is designed across the {pageIds.length} {pageIds.length === 1 ? 'page' : 'pages'} of the page list.
          </p>
        )}

        {activeTpId !== null && editing.isLoading && <p className="muted">Loading test plan...</p>}

        {shown && (
          <>
            {!editing.isLatest && (
              <p className="notice" role="note">
                Viewing version {shown.version} of {editing.latestVersion}. Only the latest version can be edited, clarified or
                approved.
              </p>
            )}
            <ul className="plan-cases">
              {shown.content.cases.map((tc, index) => (
                <TestCaseCard
                  key={tc.tc_id}
                  testCase={tc}
                  number={index + 1}
                  draft={editMode ? (draftCases?.find((d) => d.tc_id === tc.tc_id) ?? undefined) : undefined}
                  onChange={editMode ? (next) => patchCase(tc.tc_id, next) : undefined}
                  elements={elements}
                />
              ))}
            </ul>

            {editing.isLatest && (
              <div className="test-plan-actions goal-actions">
                {!editMode ? (
                  <button type="button" className="btn" onClick={startEdit} disabled={busy}>
                    Edit
                  </button>
                ) : (
                  <>
                    <button type="button" className="btn btn-primary" onClick={saveEdit} disabled={editing.saving}>
                      Save
                    </button>
                    <button type="button" className="btn" onClick={cancelEdit} disabled={editing.saving}>
                      Cancel
                    </button>
                  </>
                )}
                <button
                  type="button"
                  className="btn"
                  disabled={editMode || busy || !clarifiable || editing.hasOpenTurn || clarifyJob.running}
                  onClick={clarify}
                >
                  {editing.openAssumptionCount === 0 && editing.openUnrenderableCount > 0
                    ? 'Clarify next check'
                    : 'Clarify next assumption'}
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={editMode || busy || editing.assumptionCount > 0}
                  onClick={() => editing.approve()}
                >
                  Approve (G1)
                </button>
              </div>
            )}

            {shown.approved && (
              <p className="banner banner-complete" role="status">
                Approved (G1){approvedAt && ` at ${new Date(approvedAt).toLocaleString()}`}
              </p>
            )}

            <AssistantProgress job={clarifyJob.events} />
            <PlanClarificationPanel
              turns={editing.turns}
              content={editing.latest?.content}
              busy={busy}
              onAnswer={answerTurn}
              onSkip={skipTurn}
            />
          </>
        )}
      </section>
      {activeTpId !== null && editing.latest && (
        <CodePanel
          key={activeTpId}
          tpId={activeTpId}
          plan={editing.latest}
          startClarify={clarifyForCode}
          planEditing={editMode}
          onEditPlan={editAccepted}
        />
      )}
    </FindingLinks.Provider>
  )
}
