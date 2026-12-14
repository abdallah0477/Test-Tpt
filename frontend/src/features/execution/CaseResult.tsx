// One test of a finished run: its outcome and evidence, the tester's feedback, and the revision
// proposed from it (accept, edit or discard).
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { errorMessage } from '../../api/client'
import { listFeedback, screenshotUrl, traceUrl } from '../../api/execution'
import type { RunCase, RunResult, TestPlanVersion } from '../../api/types'
import { AssistantProgress } from '../assistant/AssistantProgress'
import { UsageBadge } from '../usage/UsageBadge'
import { ProposalView } from './ProposalView'
import { seconds } from './runText'
import type { Revision } from './useRevision'

const STATUS_LABEL: Record<RunCase['status'], string> = {
  passed: 'Passed',
  failed: 'Failed',
  error: 'Error',
  timeout: 'Timed out',
}

interface CaseResultProps {
  result: RunResult
  testCase: RunCase
  plan: TestPlanVersion
  revision: Revision
  /** The plan editor holds unsaved changes: accepting would be overwritten by saving them. */
  planEditing: boolean
  onEditPlan?: (plan: TestPlanVersion) => void
}

export function CaseResult({ result, testCase, plan, revision, planEditing, onEditPlan }: CaseResultProps) {
  const runId = result.run_id
  const tcId = testCase.tc_id
  const key = { runId, tcId }
  const [text, setText] = useState('')
  const planCase = plan.content.cases.find((c) => c.tc_id === tcId)
  const name = planCase?.title ?? testCase.test_name
  const feedbackQuery = useQuery({ queryKey: ['runFeedback', runId], queryFn: () => listFeedback(runId) })
  const feedback = (feedbackQuery.data ?? []).filter((f) => f.tc_id === tcId)
  const proposal = revision.proposals.find((p) => p.run_id === runId && p.tc_id === tcId)
  const revising = revision.target?.runId === runId && revision.target.tcId === tcId
  const ownError = revision.error?.runId === runId && revision.error.tcId === tcId ? revision.error.text : null
  const message =
    ownError ?? (revising ? revision.jobError : null) ?? (feedbackQuery.error ? errorMessage(feedbackQuery.error) : null)

  async function save() {
    if (await revision.saveFeedback(key, text.trim())) setText('')
  }

  async function propose() {
    // typed feedback is saved first: the revision is made from the stored comments
    if (text.trim()) {
      if (!(await revision.saveFeedback(key, text.trim()))) return
      setText('')
    }
    await revision.propose(key)
  }

  return (
    <li className="run-case" aria-label={`Result of ${name}`}>
      <p className="run-case-head">
        <span className={`badge run-${testCase.status}`}>{STATUS_LABEL[testCase.status]}</span>
        <strong>{name}</strong>
        <code>{testCase.test_name}</code>
        <span className="muted">{seconds(testCase.duration_ms)}</span>
      </p>
      {testCase.failed_at && <p>Failed step: {testCase.failed_at}</p>}
      {testCase.message && <p className="run-message">{testCase.message}</p>}
      {testCase.stack && (
        <details>
          <summary>Stack</summary>
          <pre className="run-stack">{testCase.stack}</pre>
        </details>
      )}
      {testCase.screenshot && (
        <a href={screenshotUrl(runId, tcId)} target="_blank" rel="noreferrer">
          <img className="run-screenshot" src={screenshotUrl(runId, tcId)} alt={`Screenshot at the end of ${name}`} />
        </a>
      )}
      {testCase.trace ? (
        <p>
          <a href={traceUrl(runId, tcId)} download>
            Download trace
          </a>
        </p>
      ) : (
        <p className="muted">
          No trace: {result.login_reused ? 'runs that reuse your login record none' : 'none was saved'}.
        </p>
      )}
      {testCase.note && <p className="muted">{testCase.note}</p>}

      {feedback.length > 0 && (
        <ul className="run-feedback" aria-label={`Feedback given on ${name}`}>
          {feedback.map((f, i) => (
            <li key={i}>{f.text}</li>
          ))}
        </ul>
      )}
      <label className="run-feedback-field">
        Feedback on {name}
        <textarea rows={2} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)} />
      </label>
      <div className="test-plan-actions goal-actions">
        <button type="button" className="btn btn-small" disabled={!text.trim() || revision.busy} onClick={save}>
          Save feedback
        </button>
        <button
          type="button"
          className="btn btn-small"
          disabled={revision.busy || !planCase || (!text.trim() && feedback.length === 0)}
          onClick={propose}
        >
          Propose a revision
        </button>
      </div>
      {!planCase && <p className="muted">This test is no longer part of the plan, so it can't be revised.</p>}
      {revising && <AssistantProgress job={revision.events} label="Revision progress" />}
      {message && (
        <p className="field-error plan-error" role="alert">
          {message}
        </p>
      )}

      {proposal && (
        <section className="proposal" aria-label={`Proposed revision of ${name}`}>
          <h5>Proposed revision</h5>
          <ProposalView proposal={proposal} />
          <UsageBadge
            usage={revision.usage?.responses.find((r) => r.response_id === proposal.response_id)}
            records={revision.usage?.records ?? []}
          />
          {planEditing && <p className="muted">Save or cancel your plan edit before accepting.</p>}
          <div className="test-plan-actions goal-actions">
            <button
              type="button"
              className="btn btn-primary"
              disabled={revision.busy || planEditing}
              onClick={() => revision.accept(proposal)}
            >
              Accept
            </button>
            {onEditPlan && (
              <button
                type="button"
                className="btn"
                title="Accept it, then adjust it in the plan editor"
                disabled={revision.busy || planEditing}
                onClick={() => revision.accept(proposal, onEditPlan)}
              >
                Edit
              </button>
            )}
            <button type="button" className="btn" disabled={revision.busy} onClick={() => revision.discard(proposal)}>
              Discard
            </button>
          </div>
        </section>
      )}
    </li>
  )
}
