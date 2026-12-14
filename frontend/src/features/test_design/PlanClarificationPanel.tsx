// The test plan's clarification conversation: open question with Answer/Skip, and earlier turns.
// Mirrors assistant/ClarificationPanel.tsx; turns are keyed by {tc_id, path} but the panel only
// ever needs `turn.question` and `turn.clr_id` (Design Notes: "Turn keying"), plus, for the open
// question, the check that will run on its {tc_id, path} item in the latest content (Story 5.6).
import { useState, type FormEvent } from 'react'
import type { PlanClarificationTurn, TestPlanContent } from '../../api/types'
import { FindingLink } from '../assistant/ResponseSections'
import { checkSentence, useTargetName, type CheckItem } from './checkSentence'

const ITEM_PATH = /^(preconditions|expected)\[(\d+)\]$/

/** The item a turn targets in `content`, or null when it no longer resolves. */
function resolveTurnItem(content: TestPlanContent | null | undefined, turn: PlanClarificationTurn): CheckItem | null {
  const tc = content?.cases.find((c) => c.tc_id === turn.tc_id)
  const m = ITEM_PATH.exec(turn.path)
  if (!tc || !m) return null
  const items: CheckItem[] = m[1] === 'preconditions' ? (tc.preconditions ?? []) : tc.expected
  return items[Number(m[2])] ?? null
}

function CheckThatWillRun({ item }: { item: CheckItem }) {
  const targetName = useTargetName(item.target)
  return <p className="clr-check muted">Check that will run: {checkSentence(item, targetName)}</p>
}

function openPlanTurn(turns: PlanClarificationTurn[]): PlanClarificationTurn | null {
  const last = turns.length > 0 ? turns[turns.length - 1] : null
  return last && last.answer == null && !last.skipped ? last : null
}

interface PlanClarificationPanelProps {
  turns: PlanClarificationTurn[]
  /** The latest plan content, to show the check behind the open question. */
  content?: TestPlanContent | null
  busy: boolean
  onAnswer: (turn: PlanClarificationTurn, text: string) => void
  onSkip: (turn: PlanClarificationTurn) => void
}

export function PlanClarificationPanel({ turns, content, busy, onAnswer, onSkip }: PlanClarificationPanelProps) {
  const open = openPlanTurn(turns)
  const openItem = open ? resolveTurnItem(content, open) : null
  const closed = turns.filter((t) => t !== open)
  const [answer, setAnswer] = useState('')

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!open || answer.trim() === '') return
    onAnswer(open, answer.trim())
    setAnswer('')
  }

  if (turns.length === 0) return null
  return (
    <section className="clarification" aria-labelledby="plan-clarification-title">
      <h3 id="plan-clarification-title">Clarification</h3>
      {closed.length > 0 && (
        <ol className="clarification-history">
          {closed.map((turn) => (
            <li key={turn.clr_id}>
              <p className="clr-question">
                <span className="badge assistant-tag">Assistant</span> {turn.question}
              </p>
              <p className="clr-answer">
                <span className="badge">You</span> {turn.skipped ? <em>Skipped</em> : turn.answer}
              </p>
            </li>
          ))}
        </ol>
      )}
      {open && (
        <form className="clarification-open" onSubmit={submit}>
          <p className="clr-question">
            <span className="badge assistant-tag">Assistant asks</span> {open.question}
            {open.target && (
              <span>
                {' '}
                <FindingLink findingRef={open.target} />
              </span>
            )}
          </p>
          {openItem && <CheckThatWillRun item={openItem} />}
          <label htmlFor={`plan-answer-${open.clr_id}`}>Your answer</label>
          <textarea id={`plan-answer-${open.clr_id}`} rows={2} value={answer} onChange={(e) => setAnswer(e.target.value)} />
          <div className="goal-actions">
            <button type="submit" className="btn btn-primary" disabled={busy || answer.trim() === ''}>
              Answer
            </button>
            <button type="button" className="btn" disabled={busy} onClick={() => onSkip(open)}>
              Skip
            </button>
          </div>
        </form>
      )}
    </section>
  )
}
