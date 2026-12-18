// A proposed revision beside the case it revises, with every changed, added and removed step and
// check marked (Story 7.3). Nothing here changes the plan; the buttons are the caller's.
import type { CaseChange, ExpectedResult, PlanProposal, Precondition, TestCase, TestStep } from '../../api/types'
import { FindingLink } from '../assistant/ResponseSections'
import { checkSentence, useTargetName } from '../test_design/checkSentence'

type Section = CaseChange['section']
type Status = CaseChange['status']

function Mark({ status }: { status?: Status }) {
  return status ? <span className={`badge change-${status}`}>{status}</span> : null
}

const itemClass = (status?: Status) => status && `proposal-item change-${status}-item`

function CheckLine({ item, status }: { item: Precondition | ExpectedResult; status?: Status }) {
  const name = useTargetName(item.target)
  return (
    <li className={itemClass(status)}>
      {item.description}
      <span className="plan-check-sentence">
        Check: {checkSentence(item, name)} {item.target && <FindingLink findingRef={item.target} />}
      </span>
      <span className={`badge badge-${item.basis}`}>{item.basis.replace('_', ' ')}</span> <Mark status={status} />
    </li>
  )
}

function StepLine({ step, status }: { step: TestStep; status?: Status }) {
  return (
    <li className={itemClass(status)}>
      {step.action}
      {step.value ? ` "${step.value}"` : ''} {step.target && <FindingLink findingRef={step.target} />}{' '}
      <Mark status={status} />
    </li>
  )
}

/** `side` picks which list index of a change applies: the current case's or the proposed one's. */
function CaseColumn({
  title,
  testCase,
  changes,
  side,
}: {
  title: string
  testCase: TestCase
  changes: CaseChange[]
  side: 'previous_index' | 'index'
}) {
  const statusOf = (section: Section, i: number) => changes.find((c) => c.section === section && c[side] === i)?.status
  const preconditions = testCase.preconditions ?? []
  return (
    <div className="proposal-column" role="group" aria-label={title}>
      <h6>{title}</h6>
      {preconditions.length > 0 && (
        <>
          <p className="proposal-section">Preconditions</p>
          <ul className="plan-checks">
            {preconditions.map((item, i) => (
              <CheckLine key={i} item={item} status={statusOf('preconditions', i)} />
            ))}
          </ul>
        </>
      )}
      <p className="proposal-section">Steps</p>
      <ol className="plan-steps">
        {testCase.steps.map((step, i) => (
          <StepLine key={i} step={step} status={statusOf('steps', i)} />
        ))}
      </ol>
      <p className="proposal-section">Expected</p>
      <ul className="plan-checks">
        {testCase.expected.map((item, i) => (
          <CheckLine key={i} item={item} status={statusOf('expected', i)} />
        ))}
      </ul>
    </div>
  )
}

export function ProposalView({ proposal }: { proposal: PlanProposal }) {
  const changes = proposal.changes ?? []
  return (
    <>
      {proposal.application_warning && (
        <p className="notice" role="note">
          {proposal.application_warning}
        </p>
      )}
      {proposal.plan_moved && (
        <p className="muted">
          The plan changed since this run (it ran plan version {proposal.run_plan_version}); the case of version{' '}
          {proposal.base_version} was revised.
        </p>
      )}
      {changes.length === 0 && <p className="muted">
          This revision changes nothing. The test may already do what you asked; if not, write the change as one
          precise instruction, such as “Add an expected result: …”.
        </p>}
      <div className="proposal-columns">
        <CaseColumn title="Current" testCase={proposal.previous} changes={changes} side="previous_index" />
        <CaseColumn title="Proposed" testCase={proposal.case} changes={changes} side="index" />
      </div>
    </>
  )
}
