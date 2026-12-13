// Test plan panel (Story 5.5): generate -> view/version-picker -> edit -> clarify -> approve.
// Reuses useJobEvents (via useTestPlanJob) for generate/clarify, FindingLink for every Finding
// reference, and UsagePanel as-is (mounted elsewhere in the side area; it already covers
// test_design model calls). Editing, clarifying and approving only ever act on the latest version.
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { listPlans, startClarify, startPlan } from '../../api/testDesign'
import type { EditTestCase, PlanClarificationTurn, Session, TestCase } from '../../api/types'
import { AssistantProgress } from '../assistant/AssistantProgress'
import { PlanClarificationPanel } from './PlanClarificationPanel'
import { TestCaseCard } from './TestCaseCard'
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
}

/** Test plan panel: next to the Scope panel, in the Inspection workspace's side area. */
export function TestPlanPanel({ session, inspectionId, scopeCount }: TestPlanPanelProps) {
  const queryClient = useQueryClient()
  const sessionId = session?.session_id ?? null
  const [tpId, setTpId] = useState<string | null>(null)
  const [editMode, setEditMode] = useState(false)
  const [draftCases, setDraftCases] = useState<EditTestCase[] | null>(null)

  const plansQuery = useQuery({
    queryKey: ['testPlans', sessionId],
    queryFn: () => listPlans(sessionId!),
    enabled: sessionId !== null,
  })
  // Default to the most recently created plan of this Inspection, until the tester opens another.
  const forThisInspection = (plansQuery.data ?? []).filter((p) => p.inspection_id === inspectionId)
  const defaultTpId = forThisInspection.length > 0 ? forThisInspection[forThisInspection.length - 1].tp_id : null
  const activeTpId = tpId ?? defaultTpId

  const editing = useTestPlanEditing(activeTpId)

  const generateJob = useTestPlanJob(async (data) => {
    setTpId(data.result_id)
    setEditMode(false)
    setDraftCases(null)
    if (sessionId) void queryClient.invalidateQueries({ queryKey: ['testPlans', sessionId] })
  })

  const clarifyJob = useTestPlanJob(async (data) => {
    if (!activeTpId) return
    await editing.addTurn(data.result_id)
  })

  const busy = editing.saving || editing.answering || editing.skipping || editing.approving

  function startEdit() {
    if (!editing.shown) return
    setDraftCases(editing.shown.content.cases.map(draftOf))
    setEditMode(true)
    editing.clearMessage()
  }

  function cancelEdit() {
    setEditMode(false)
    setDraftCases(null)
    editing.clearMessage()
  }

  async function saveEdit() {
    if (!draftCases) return
    try {
      await editing.saveEdit({ cases: draftCases })
      setEditMode(false)
      setDraftCases(null)
    } catch {
      // editing.message already carries the error
    }
  }

  function patchCase(tcId: string, next: EditTestCase) {
    setDraftCases((cases) => (cases ? cases.map((c) => (c.tc_id === tcId ? next : c)) : cases))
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
  const approvedForShown =
    shown !== null && approvalTarget !== undefined && 'version' in approvalTarget && approvalTarget.version === shown.version

  return (
    <section className="test-plan-panel" aria-labelledby="test-plan-title">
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
        {activeTpId === null && (
          <button
            type="button"
            className="btn btn-primary"
            disabled={!sessionId || scopeCount === 0 || generateJob.running}
            onClick={() => sessionId && generateJob.start(() => startPlan(sessionId))}
          >
            Generate test plan
          </button>
        )}
      </div>

      <AssistantProgress job={generateJob.events} />
      {(generateJob.error || clarifyJob.error || editing.message || editing.loadError) && (
        <p className="field-error" role="alert">
          {generateJob.error ?? clarifyJob.error ?? editing.message ?? editing.loadError}
        </p>
      )}

      {activeTpId === null && scopeCount === 0 && <p className="muted">Select Findings into the Scope to design a test plan.</p>}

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
                disabled={editMode || busy || editing.openAssumptionCount === 0 || editing.hasOpenTurn || clarifyJob.running}
                onClick={() => activeTpId && clarifyJob.start(() => startClarify(activeTpId))}
              >
                Clarify next assumption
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

          {approvedForShown && editing.approval?.approved_at && (
            <p className="banner banner-complete" role="status">
              Approved (G1) at {new Date(editing.approval.approved_at).toLocaleString()}
            </p>
          )}

          <AssistantProgress job={clarifyJob.events} />
          <PlanClarificationPanel turns={editing.turns} busy={busy} onAnswer={answerTurn} onSkip={skipTurn} />
        </>
      )}
    </section>
  )
}
