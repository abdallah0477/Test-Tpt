// One test case: title/purpose, preconditions/expected (basis badge + FindingLink), steps.
// Editable fields (title, purpose, a precondition/expected's text and basis) render only when
// `draft`/`onChange` are given (Edit mode); steps stay read-only -- they are the structural,
// Finding-targeted part of the case and are not part of this story's edit surface.
import type { EditPrecondition, EditTestCase, ExpectedResult, Precondition, TestCase, TestStep } from '../../api/types'
import { FindingLink } from '../assistant/ResponseSections'

type CheckItem = Precondition | ExpectedResult | EditPrecondition

function checkText(item: CheckItem): string {
  const parts = [item.description, item.check ? `${item.check}${item.attribute ? ` ${item.attribute}` : ''}` : null, item.value]
  return parts.filter((p): p is string => !!p).join(' — ')
}

function BasisBadge({ basis }: { basis: CheckItem['basis'] }) {
  return <span className={`badge badge-${basis}`}>{basis.replace('_', ' ')}</span>
}

/** One precondition/expected result: text + basis badge + FindingLink; editable when `onChange` is given. */
function CheckRow({ item, onChange }: { item: CheckItem; onChange?: (next: EditPrecondition) => void }) {
  const editable = item.basis !== 'observed' // code recomputes `observed`; never editable by the tester
  return (
    <li className="plan-check">
      <span className="plan-check-text">
        {checkText(item)}
        {item.target && (
          <>
            {' '}
            <FindingLink findingRef={item.target} />
          </>
        )}
      </span>
      <BasisBadge basis={item.basis} />
      {onChange && editable && (
        <label className="plan-check-confirm">
          <input
            type="checkbox"
            checked={item.basis === 'tester_confirmed'}
            onChange={(e) => onChange({ ...item, basis: e.target.checked ? 'tester_confirmed' : 'assumption' })}
          />
          Tester confirmed
        </label>
      )}
    </li>
  )
}

function stepText(step: TestStep): string {
  const value = step.value ? ` "${step.value}"` : ''
  return `${step.action}${value}`
}

export function TestCaseCard({
  testCase,
  number,
  draft,
  onChange,
}: {
  testCase: TestCase
  number: number
  /** Present only in Edit mode; `onChange` replaces this case's draft. */
  draft?: EditTestCase
  onChange?: (next: EditTestCase) => void
}) {
  const editing = draft !== undefined && onChange !== undefined
  const preconditions: CheckItem[] = draft ? (draft.preconditions ?? []) : (testCase.preconditions ?? [])
  const expected: CheckItem[] = draft ? (draft.expected ?? []) : testCase.expected

  function patch(fields: Partial<EditTestCase>) {
    if (draft && onChange) onChange({ ...draft, ...fields })
  }

  function patchPrecondition(index: number, next: EditPrecondition) {
    if (!draft || !onChange) return
    const next_preconditions = draft.preconditions ? [...draft.preconditions] : []
    next_preconditions[index] = next
    onChange({ ...draft, preconditions: next_preconditions })
  }

  function patchExpected(index: number, next: EditPrecondition) {
    if (!draft || !onChange) return
    const next_expected = draft.expected ? [...draft.expected] : []
    next_expected[index] = next
    onChange({ ...draft, expected: next_expected })
  }

  return (
    <li className="plan-case" aria-labelledby={`case-title-${testCase.tc_id}`}>
      <div className="plan-case-head">
        <span className="plan-case-number">{number}</span>
        {editing ? (
          <input
            className="plan-case-title-input"
            aria-label={`Title of case ${number}`}
            value={draft.title}
            onChange={(e) => patch({ title: e.target.value })}
          />
        ) : (
          <h4 id={`case-title-${testCase.tc_id}`}>{testCase.title}</h4>
        )}
      </div>
      {editing ? (
        <label className="plan-case-purpose-field">
          Purpose
          <textarea rows={2} value={draft.purpose} onChange={(e) => patch({ purpose: e.target.value })} />
        </label>
      ) : (
        testCase.purpose && <p className="plan-case-purpose muted">{testCase.purpose}</p>
      )}

      {preconditions.length > 0 && (
        <>
          <h5>Preconditions</h5>
          <ul className="plan-checks">
            {preconditions.map((item, i) => (
              <CheckRow key={i} item={item} onChange={editing ? (next) => patchPrecondition(i, next) : undefined} />
            ))}
          </ul>
        </>
      )}

      <h5>Steps</h5>
      <ol className="plan-steps">
        {testCase.steps.map((step, i) => (
          <li key={i}>
            {stepText(step)}
            {step.target && (
              <>
                {' '}
                <FindingLink findingRef={step.target} />
              </>
            )}
          </li>
        ))}
      </ol>

      <h5>Expected</h5>
      <ul className="plan-checks">
        {expected.map((item, i) => (
          <CheckRow key={i} item={item} onChange={editing ? (next) => patchExpected(i, next) : undefined} />
        ))}
      </ul>
    </li>
  )
}
