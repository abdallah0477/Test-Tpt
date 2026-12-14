// One flagged member of a repair: the old element and the new one(s) side by side with crops,
// differences and scores, the model's explanation with its usage badge, and the cases it affects.
// An ambiguous member is a question: one candidate, "None of these", or skip; nothing is preselected.
import { useState } from 'react'
import { inspectionUrls } from '../../api/inspection'
import type {
  FieldDifference,
  FindingRef,
  LocatorCandidate,
  RepairCandidate,
  RepairExplanation,
  RepairLocator,
  RepairMember,
  SessionUsage,
} from '../../api/types'
import { FindingLink, ResponseSectionsView } from '../assistant/ResponseSections'
import { resolveRef, useFindingLinks } from '../assistant/findingLinks'
import { findingName } from '../inspection/findingText'
import { UsageBadge } from '../usage/UsageBadge'
import { STATUS_TITLE, isRef, memberKey, sameRef, scoreText } from './repairText'

type Choice = FindingRef | 'none' | 'skip'

const FIELD_LABEL: Record<FieldDifference['field'], string> = {
  accessible_name: 'Accessible name',
  label: 'Label',
  id: 'id',
  data_testid: 'Test id',
  name: 'name',
  type: 'type',
  container: 'Container',
}

/** A crop of one element, its name and the locator that finds it. */
function ElementView({
  title,
  finding,
  locator,
  children,
}: {
  title: string
  finding: FindingRef
  locator: Pick<RepairLocator | LocatorCandidate, 'expr'> | null | undefined
  children?: React.ReactNode
}) {
  const links = useFindingLinks()
  const resolved = resolveRef(links, finding)
  const name = resolved.finding ? findingName(resolved.finding) : finding.finding_id
  return (
    <div className="repair-element">
      <p className="repair-element-title">{title}</p>
      <img
        className="crop repair-crop"
        src={inspectionUrls.crop(finding.inspection_id, finding.finding_id)}
        alt={`${title}: ${name}`}
        loading="lazy"
      />
      <p>
        <FindingLink findingRef={finding} />
      </p>
      {locator ? <code className="member-expr">{locator.expr}</code> : <p className="muted">No unique locator.</p>}
      {children}
    </div>
  )
}

function Differences({ candidate }: { candidate: RepairCandidate }) {
  const differences = candidate.differences ?? []
  if (differences.length === 0) return <p className="muted">No fingerprint differences.</p>
  return (
    <table className="repair-differences">
      <caption className="visually-hidden">Differences from the old element</caption>
      <thead>
        <tr>
          <th scope="col">Field</th>
          <th scope="col">Old</th>
          <th scope="col">New</th>
        </tr>
      </thead>
      <tbody>
        {differences.map((d) => (
          <tr key={d.field}>
            <th scope="row">{FIELD_LABEL[d.field]}</th>
            <td>{d.old ?? '—'}</td>
            <td>{d.new ?? '—'}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Explanation({
  explanation,
  usage,
}: {
  explanation: RepairExplanation | undefined
  usage: SessionUsage | undefined
}) {
  if (!explanation) return <p className="muted">No explanation yet. The evidence above is complete without it.</p>
  return (
    <div className="repair-explanation">
      <p className="repair-element-title">Assistant explanation</p>
      {explanation.status !== 'unavailable' && <ResponseSectionsView sections={explanation.sections} />}
      {explanation.withheld_notice && <p className="notice">{explanation.withheld_notice}</p>}
      {explanation.note && (
        <p className="muted" role="note">
          {explanation.note}
        </p>
      )}
      {explanation.response_id && (
        <UsageBadge
          usage={usage?.responses.find((r) => r.response_id === explanation.response_id)}
          records={usage?.records ?? []}
        />
      )}
    </div>
  )
}

function answerText(member: RepairMember): string | null {
  const choice = member.answer?.choice
  if (!choice) return null
  if (choice === 'none') return member.status === 'changed' ? 'You said: not the same element.' : 'You said: none of these.'
  if (choice === 'skip') return 'You skipped this question: the member stays unrepaired.'
  const index = (member.candidates ?? []).findIndex((c) => sameRef(c.finding, choice))
  return `You chose candidate ${index + 1} (${member.answer?.locator?.expr ?? choice.finding_id}).`
}

interface RepairMemberCardProps {
  member: RepairMember
  explanation: RepairExplanation | undefined
  usage: SessionUsage | undefined
  /** "tc_1 title" of each case using the member. */
  affected: string[]
  /** False once the repair is applied: answers are only shown. */
  editable: boolean
  busy: boolean
  onAnswer: (member: string, choice: Choice) => void
}

export function RepairMemberCard({ member, explanation, usage, affected, editable, busy, onAnswer }: RepairMemberCardProps) {
  const key = memberKey(member)
  const candidates = member.candidates ?? []
  const stored = member.answer?.choice ?? null
  // the tester's own stored answer is shown; nothing else is ever selected for them
  const [picked, setPicked] = useState<Choice | null>(stored === 'skip' ? null : stored)
  const pickedIndex = isRef(picked) ? candidates.findIndex((c) => sameRef(c.finding, picked)) : -1
  const answered = answerText(member)

  return (
    <li className={`repair-member repair-${member.status}`} aria-label={`Member ${key}`}>
      <p className="repair-member-head">
        <span className={`badge repair-status-${member.status}`}>{STATUS_TITLE[member.status]}</span>
        <code>{key}</code>
      </p>

      <div className="repair-columns">
        <ElementView title="Before" finding={member.old_finding} locator={member.old_locator} />

        {member.status === 'changed' && member.chosen && (
          <ElementView title="Now" finding={member.chosen.finding} locator={member.chosen.locator}>
            {candidates[0] && (
              <>
                <p>{scoreText(candidates[0].score)}</p>
                <Differences candidate={candidates[0]} />
              </>
            )}
          </ElementView>
        )}

        {member.status === 'missing' && (
          <div className="repair-element">
            <p className="repair-element-title">Now</p>
            <p>Nothing on the new page matches this element.</p>
          </div>
        )}
      </div>

      {member.status === 'missing' && candidates.length > 0 && (
        <details>
          <summary>Closest elements (below the match threshold)</summary>
          <ul className="repair-closest">
            {candidates.map((c) => (
              <li key={c.finding.finding_id}>
                <FindingLink findingRef={c.finding} /> {scoreText(c.score)}
              </li>
            ))}
          </ul>
        </details>
      )}

      {member.status === 'ambiguous' && (
        <fieldset className="repair-question" disabled={!editable || busy}>
          <legend>Which element is {member.name} now?</legend>
          <div className="repair-columns">
            {candidates.map((c, index) => (
              <div key={`${c.finding.inspection_id}/${c.finding.finding_id}`} className="repair-candidate">
                <label className="repair-choice">
                  <input
                    type="radio"
                    name={`answer-${key}`}
                    checked={pickedIndex === index}
                    disabled={!c.locator}
                    onChange={() => setPicked(c.finding)}
                  />
                  Candidate {index + 1}
                </label>
                <ElementView title={`Candidate ${index + 1}`} finding={c.finding} locator={c.locator}>
                  <p>{scoreText(c.score)}</p>
                  <Differences candidate={c} />
                </ElementView>
              </div>
            ))}
          </div>
          <label className="repair-choice">
            <input type="radio" name={`answer-${key}`} checked={picked === 'none'} onChange={() => setPicked('none')} />
            None of these
          </label>
          {editable && (
            <div className="test-plan-actions goal-actions">
              <button
                type="button"
                className="btn btn-primary btn-small"
                disabled={picked === null || busy}
                onClick={() => picked !== null && onAnswer(key, picked)}
              >
                Save answer
              </button>
              <button type="button" className="btn btn-small" disabled={busy} onClick={() => onAnswer(key, 'skip')}>
                Skip
              </button>
            </div>
          )}
        </fieldset>
      )}

      {answered && (
        <p className="repair-answer" role="status">
          {answered}
        </p>
      )}

      {member.status === 'changed' && member.chosen && editable && (
        <div className="test-plan-actions goal-actions">
          {stored === 'none' ? (
            <button
              type="button"
              className="btn btn-small"
              disabled={busy}
              onClick={() => member.chosen && onAnswer(key, member.chosen.finding)}
            >
              Use this match
            </button>
          ) : (
            <button type="button" className="btn btn-small" disabled={busy} onClick={() => onAnswer(key, 'none')}>
              Not the same element
            </button>
          )}
        </div>
      )}

      {(member.status === 'changed' || member.status === 'ambiguous') && (
        <Explanation explanation={explanation} usage={usage} />
      )}

      <p className="repair-affected">
        {affected.length === 0 ? 'No test uses this member.' : `Affected tests: ${affected.join(', ')}`}
      </p>
    </li>
  )
}
