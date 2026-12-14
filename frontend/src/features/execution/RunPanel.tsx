// Run panel (Story 7.5), below the Code panel, for the code version picked there: approve to run
// (G3), run, approve a rerun (G4), live progress, and the results of every run of this code with
// feedback and revision per test.
import { useState } from 'react'
import type { Run, TestCodeVersion, TestPlanVersion } from '../../api/types'
import { AssistantProgress } from '../assistant/AssistantProgress'
import { CaseResult } from './CaseResult'
import { seconds } from './runText'
import { useRevision } from './useRevision'
import { useRuns } from './useRuns'

export interface RunPanelProps {
  /** The latest plan version: accepted revisions are saved on top of it. */
  plan: TestPlanVersion
  /** The code version picked in the Code panel. */
  code: TestCodeVersion
  versions: number[]
  /** The version's latest static and live checks both passed. */
  checksPassed: boolean
  planEditing?: boolean
  /** Opens the plan editor on this plan version ("Edit" on a proposal). */
  onEditPlan?: (plan: TestPlanVersion) => void
}

export function RunPanel({ plan, code, versions, checksPassed, planEditing = false, onEditPlan }: RunPanelProps) {
  const runs = useRuns(code, versions)
  const revision = useRevision(plan)
  const [reuseLogin, setReuseLogin] = useState(false)
  const [unchecked, setUnchecked] = useState<string[]>([])
  const [toggled, setToggled] = useState<Record<string, boolean>>({})

  const cases = code.content.cases
  const chosen = cases.filter((c) => !unchecked.includes(c.tc_id)).map((c) => c.tc_id)
  const ready = runs.loaded && !runs.busy
  const canRun =
    ready && runs.approved && code.approved && checksPassed && (!runs.hasRun || (runs.rerunApproved && chosen.length > 0))

  function hint(): string | null {
    if (!code.approved) return 'Approve the code (G2) before approving it to run.'
    if (!runs.loaded) return null
    if (runs.running) return 'A run is in progress.'
    if (!checksPassed) return 'The static and live checks of this version must pass before it can run.'
    if (!runs.approved) return `Approve code version ${code.version} to run it.`
    if (runs.hasRun && !runs.rerunApproved) return 'This version has run: approve a rerun to run it again.'
    return null
  }

  /** The newest run and any run with an open proposal start out open. */
  const isOpen = (run: Run, index: number) =>
    toggled[run.run_id] ?? (index === 0 || revision.proposals.some((p) => p.run_id === run.run_id))

  return (
    <section className="run-panel" aria-labelledby="run-panel-title">
      <h2 id="run-panel-title" className="section-title">
        Run
      </h2>
      <p className="muted">Code version {code.version}</p>

      {runs.hasRun && (
        <fieldset className="run-tests">
          <legend>Tests to rerun</legend>
          {cases.map((c) => (
            <label key={c.tc_id}>
              <input
                type="checkbox"
                checked={!unchecked.includes(c.tc_id)}
                onChange={(e) =>
                  setUnchecked((ids) => (e.target.checked ? ids.filter((id) => id !== c.tc_id) : [...ids, c.tc_id]))
                }
              />
              {c.title}
            </label>
          ))}
        </fieldset>
      )}
      <label className="run-option">
        <input type="checkbox" checked={reuseLogin} onChange={(e) => setReuseLogin(e.target.checked)} />
        Reuse my login
      </label>
      <p className="muted">Tests start signed in as you are in the live browser. Such runs record no trace.</p>

      <div className="test-plan-actions goal-actions">
        <button
          type="button"
          className="btn"
          disabled={!ready || !code.approved || runs.approved}
          onClick={runs.approveRun}
        >
          Approve to run (G3)
        </button>
        {runs.hasRun && (
          <button
            type="button"
            className="btn"
            disabled={!ready || !code.approved || runs.rerunApproved}
            onClick={runs.approveRerun}
          >
            Approve rerun (G4)
          </button>
        )}
        <button
          type="button"
          className="btn btn-primary"
          disabled={!canRun}
          onClick={() =>
            // the first run is always every test; `null` also means all
            runs.start({ reuseLogin, tcIds: runs.hasRun && chosen.length < cases.length ? chosen : null })
          }
        >
          Run tests
        </button>
      </div>
      {hint() && <p className="muted">{hint()}</p>}
      {runs.error && (
        <p className="field-error plan-error" role="alert">
          {runs.error}
        </p>
      )}
      <AssistantProgress job={runs.events} label="Run progress" />

      {revision.accepted && revision.accepted.version === plan.version && !plan.approved && (
        <p className="notice" role="status">
          {revision.accepted.changed
            ? `Revision saved as plan version ${revision.accepted.version}.`
            : 'The revision changes nothing.'}{' '}
          The plan needs approval again (G1): first confirm, in the plan editor, any check still marked assumption. Then
          generate and check the code, approve it (G2) and approve it to run (G3).
        </p>
      )}

      {runs.runs.length > 0 && <h3>Runs</h3>}
      <ul className="run-list">
        {runs.runs.map((run, index) => {
          const result = run.result ?? null
          const open = result !== null && isOpen(run, index)
          const results = result?.cases ?? []
          const passed = results.filter((c) => c.status === 'passed').length
          return (
            <li key={run.run_id} className="run">
              <button
                type="button"
                className="run-head"
                aria-expanded={open}
                disabled={!result}
                onClick={() => setToggled((t) => ({ ...t, [run.run_id]: !open }))}
              >
                <span className={`badge run-${result?.status ?? 'running'}`}>
                  {result ? (result.status === 'passed' ? 'Passed' : 'Failed') : 'Running…'}
                </span>{' '}
                Run {runs.runs.length - index}, code version {run.version}
                {result && `: ${passed} of ${results.length} passed`}
              </button>
              {result && open && (
                <>
                  <p className="muted">
                    Started {new Date(result.started_at).toLocaleString()}. Browser time: {seconds(result.browser_ms)}
                    {result.login_reused && '. Login reused'}
                  </p>
                  {result.reason && <p className="field-error">{result.reason}</p>}
                  <ul className="run-cases">
                    {results.map((c) => (
                      <CaseResult
                        key={c.tc_id}
                        result={result}
                        testCase={c}
                        plan={plan}
                        revision={revision}
                        planEditing={planEditing}
                        onEditPlan={onEditPlan}
                      />
                    ))}
                  </ul>
                </>
              )}
            </li>
          )
        })}
      </ul>
    </section>
  )
}
