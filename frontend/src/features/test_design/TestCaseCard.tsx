// One test case: title/purpose, preconditions/expected (basis badge + FindingLink), steps.
// Editable fields (title, purpose, a precondition/expected's check kind/attribute/value and basis)
// render only when `draft`/`onChange` are given (Edit mode); steps stay read-only -- they are the structural,
// Finding-targeted part of the case and are not part of this story's edit surface.
import type { EditPrecondition, EditTestCase, TestCase, TestStep } from '../../api/types'
import { FindingLink } from '../assistant/ResponseSections'
import { CHECK_KINDS, VALUE_CHECKS, checkSentence, useTargetName, type CheckItem, type CheckKind } from './checkSentence'

function BasisBadge({ basis }: { basis: CheckItem['basis'] }) {
  return <span className={`badge badge-${basis}`}>{basis.replace('_', ' ')}</span>
}

/** One precondition/expected result: description, the check that will run (in plain words) + FindingLink,
 * basis badge; editable when `onChange` is given. Any change to the check sets basis back to `assumption`,
 * so "Tester confirmed" is always about the check shown (Story 5.6). The target Finding never changes:
 * it is taken from `original` (the stored item), dropped only for a note or a URL check, which have none. */
function CheckRow({
  item,
  original,
  label,
  allowNone,
  onChange,
}: {
  item: CheckItem
  original?: CheckItem
  label: string
  allowNone: boolean
  onChange?: (next: EditPrecondition) => void
}) {
  const editable = item.basis !== 'observed' // code recomputes `observed`; never editable by the tester
  const targetName = useTargetName(item.target)
  const sentence = checkSentence(item, targetName)

  function changeKind(kind: CheckKind | null) {
    if (!onChange) return
    const keepsTarget = kind !== null && kind !== 'url_contains'
    onChange({
      ...item,
      check: kind,
      target: keepsTarget ? (original?.target ?? item.target ?? null) : null,
      attribute: kind === 'attribute_equals' ? (item.attribute ?? '') : null,
      value: kind !== null && VALUE_CHECKS.includes(kind) ? (item.value ?? '') : null,
      basis: 'assumption',
    })
  }

  return (
    <li className="plan-check">
      <span className="plan-check-text">
        {item.description}
        <span className="plan-check-sentence">
          {item.description ? ' ' : ''}Check: {sentence}
          {item.target && (
            <>
              {' '}
              <FindingLink findingRef={item.target} />
            </>
          )}
        </span>
      </span>
      <BasisBadge basis={item.basis} />
      {onChange && editable && (
        <>
          <span className="plan-check-edit">
            <select
              aria-label={`Check kind of ${label}`}
              value={item.check ?? ''}
              onChange={(e) => changeKind(e.target.value === '' ? null : (e.target.value as CheckKind))}
            >
              {(allowNone || item.check == null) && <option value="">none (note only)</option>}
              {CHECK_KINDS.map((kind) => (
                <option key={kind} value={kind}>
                  {kind}
                </option>
              ))}
            </select>
            {item.check === 'attribute_equals' && (
              <input
                aria-label={`Attribute of ${label}`}
                placeholder="attribute"
                value={item.attribute ?? ''}
                onChange={(e) => onChange({ ...item, attribute: e.target.value, basis: 'assumption' })}
              />
            )}
            {item.check != null && VALUE_CHECKS.includes(item.check) && (
              <input
                aria-label={`Value of ${label}`}
                placeholder="value"
                value={item.value ?? ''}
                onChange={(e) => onChange({ ...item, value: e.target.value, basis: 'assumption' })}
              />
            )}
          </span>
          <label className="plan-check-confirm">
            <input
              type="checkbox"
              checked={item.basis === 'tester_confirmed'}
              onChange={(e) => onChange({ ...item, basis: e.target.checked ? 'tester_confirmed' : 'assumption' })}
            />
            Tester confirmed
          </label>
        </>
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
              <CheckRow
                key={i}
                item={item}
                original={(testCase.preconditions ?? [])[i]}
                label={`precondition ${i + 1} of case ${number}`}
                allowNone
                onChange={editing ? (next) => patchPrecondition(i, next) : undefined}
              />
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
          <CheckRow
            key={i}
            item={item}
            original={testCase.expected[i]}
            label={`expected result ${i + 1} of case ${number}`}
            allowNone={false}
            onChange={editing ? (next) => patchExpected(i, next) : undefined}
          />
        ))}
      </ul>
    </li>
  )
}
