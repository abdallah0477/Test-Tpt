// One test case: title/purpose, preconditions/expected (basis badge + FindingLink), steps.
// In Edit mode (`draft`/`onChange` given) the tester edits title and purpose, adds, removes,
// reorders and changes steps, and adds and removes preconditions and expected results. A check the
// page already proves (`observed`) can only be kept or removed. Fit is checked by the backend on save.
import type { EditPrecondition, EditTestCase, FindingRef, TestCase, TestStep } from '../../api/types'
import { FindingLink } from '../assistant/ResponseSections'
import { CHECK_KINDS, VALUE_CHECKS, checkSentence, useTargetName, type CheckItem, type CheckKind } from './checkSentence'

/** An element of one of the plan's pages that a step or check can target. */
export interface ElementOption {
  ref: FindingRef
  label: string
  startPage: boolean
}

type StepAction = TestStep['action']

const ACTIONS: readonly StepAction[] = ['goto', 'click', 'fill', 'select', 'check', 'uncheck', 'press', 'hover']
const VALUE_ACTIONS: readonly StepAction[] = ['goto', 'fill', 'select', 'press']

const keyOf = (ref: FindingRef) => `${ref.inspection_id}/${ref.finding_id}`

const isTextCheck = (kind: CheckKind | null | undefined) => kind === 'visible' || kind === 'hidden'

function BasisBadge({ basis }: { basis: CheckItem['basis'] }) {
  return <span className={`badge badge-${basis}`}>{basis.replace('_', ' ')}</span>
}

function ElementSelect({
  label,
  value,
  elements,
  allowNone,
  onChange,
}: {
  label: string
  value: FindingRef | null | undefined
  elements: ElementOption[]
  allowNone: boolean
  onChange: (next: FindingRef | null) => void
}) {
  const current = value ? keyOf(value) : ''
  return (
    <select
      aria-label={label}
      value={current}
      onChange={(e) => onChange(elements.find((o) => keyOf(o.ref) === e.target.value)?.ref ?? null)}
    >
      {(allowNone || !value) && <option value="">no element</option>}
      {value && !elements.some((o) => keyOf(o.ref) === current) && <option value={current}>{value.finding_id}</option>}
      {elements.map((o) => (
        <option key={keyOf(o.ref)} value={keyOf(o.ref)}>
          {o.label}
        </option>
      ))}
    </select>
  )
}

/** One precondition/expected result: description, the check that will run (in plain words) + FindingLink,
 * basis badge; editable when `onChange` is given. Any change to the check sets basis back to `assumption`,
 * so "Tester confirmed" is always about the check shown (Story 5.6). A note or a URL check has no element. */
function CheckRow({
  item,
  label,
  allowNone,
  elements,
  onChange,
  onRemove,
}: {
  item: CheckItem
  label: string
  allowNone: boolean
  elements: ElementOption[]
  onChange?: (next: EditPrecondition) => void
  onRemove?: () => void
}) {
  const editable = item.basis !== 'observed' // code recomputes `observed`; never editable by the tester
  const targetName = useTargetName(item.target)
  const sentence = checkSentence(item, targetName)
  const needsText = !item.target && isTextCheck(item.check)

  function change(fields: Partial<EditPrecondition>) {
    onChange?.({ ...item, ...fields, basis: 'assumption' })
  }

  function changeKind(kind: CheckKind | null) {
    const target = kind !== null && kind !== 'url_contains' ? (item.target ?? null) : null
    const needsValue = kind !== null && (VALUE_CHECKS.includes(kind) || (!target && isTextCheck(kind)))
    change({
      check: kind,
      target,
      attribute: kind === 'attribute_equals' ? (item.attribute ?? '') : null,
      value: needsValue ? (item.value ?? '') : null,
    })
  }

  function changeElement(target: FindingRef | null) {
    // a description written about another element would mislead; the check itself says what runs
    change({ target, ...(target ? { description: null } : {}), ...(target && isTextCheck(item.check) ? { value: null } : {}) })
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
            {item.check != null && item.check !== 'url_contains' && (
              <ElementSelect
                label={`Element of ${label}`}
                value={item.target}
                elements={elements}
                allowNone
                onChange={changeElement}
              />
            )}
            {!item.target && item.check !== 'url_contains' && (
              <input
                aria-label={`Description of ${label}`}
                placeholder="what is checked"
                value={item.description ?? ''}
                onChange={(e) => change({ description: e.target.value })}
              />
            )}
            {item.check === 'attribute_equals' && (
              <input
                aria-label={`Attribute of ${label}`}
                placeholder="attribute"
                value={item.attribute ?? ''}
                onChange={(e) => change({ attribute: e.target.value })}
              />
            )}
            {item.check != null && (VALUE_CHECKS.includes(item.check) || needsText) && (
              <input
                aria-label={`Value of ${label}`}
                placeholder={needsText ? 'text to look for' : 'value'}
                value={item.value ?? ''}
                onChange={(e) => change({ value: e.target.value })}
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
      {onRemove && (
        <button type="button" className="btn btn-small" aria-label={`Remove ${label}`} onClick={onRemove}>
          Remove
        </button>
      )}
    </li>
  )
}

function StepEditor({
  step,
  label,
  elements,
  onChange,
  onMoveUp,
  onMoveDown,
  onRemove,
}: {
  step: TestStep
  label: string
  elements: ElementOption[]
  onChange: (next: TestStep) => void
  onMoveUp?: () => void
  onMoveDown?: () => void
  onRemove: () => void
}) {
  function changeAction(action: StepAction) {
    onChange({
      action,
      target: action === 'goto' ? null : (step.target ?? elements[0]?.ref ?? null),
      value: VALUE_ACTIONS.includes(action) ? (step.value ?? '') : null,
    })
  }

  return (
    <li className="plan-step-edit">
      <select
        aria-label={`Action of ${label}`}
        value={step.action}
        onChange={(e) => changeAction(e.target.value as StepAction)}
      >
        {ACTIONS.map((action) => (
          <option key={action} value={action}>
            {action}
          </option>
        ))}
      </select>
      {step.action !== 'goto' && (
        <ElementSelect
          label={`Element of ${label}`}
          value={step.target}
          elements={elements}
          allowNone={false}
          onChange={(target) => onChange({ ...step, target })}
        />
      )}
      {VALUE_ACTIONS.includes(step.action) && (
        <input
          aria-label={`Value of ${label}`}
          placeholder={step.action === 'goto' ? 'URL' : step.action === 'press' ? 'key, e.g. Enter' : 'value'}
          value={step.value ?? ''}
          onChange={(e) => onChange({ ...step, value: e.target.value })}
        />
      )}
      <button type="button" className="btn btn-small" aria-label={`Move ${label} up`} disabled={!onMoveUp} onClick={onMoveUp}>
        ↑
      </button>
      <button
        type="button"
        className="btn btn-small"
        aria-label={`Move ${label} down`}
        disabled={!onMoveDown}
        onClick={onMoveDown}
      >
        ↓
      </button>
      <button type="button" className="btn btn-small" aria-label={`Remove ${label}`} onClick={onRemove}>
        Remove
      </button>
    </li>
  )
}

function stepText(step: TestStep): string {
  const value = step.value ? ` "${step.value}"` : ''
  return `${step.action}${value}`
}

const replaced = <T,>(list: T[], index: number, next: T) => list.map((x, i) => (i === index ? next : x))
const removed = <T,>(list: T[], index: number) => list.filter((_, i) => i !== index)
const swapped = <T,>(list: T[], a: number, b: number) => list.map((x, i) => (i === a ? list[b] : i === b ? list[a] : x))

/** A new check on the first element, or on a text of the page when there is none. */
function newCheck(targets: ElementOption[]): EditPrecondition {
  const target = targets[0]?.ref ?? null
  return { target, description: null, check: 'visible', attribute: null, value: target ? null : '', basis: 'assumption' }
}

export function TestCaseCard({
  testCase,
  number,
  draft,
  onChange,
  elements = [],
}: {
  testCase: TestCase
  number: number
  /** Present only in Edit mode; `onChange` replaces this case's draft. */
  draft?: EditTestCase
  onChange?: (next: EditTestCase) => void
  /** What steps and checks can target; preconditions only the start page's. */
  elements?: ElementOption[]
}) {
  const editing = draft !== undefined && onChange !== undefined
  const preconditions: EditPrecondition[] = draft ? (draft.preconditions ?? []) : (testCase.preconditions ?? [])
  const expected: EditPrecondition[] = draft ? (draft.expected ?? []) : testCase.expected
  const steps: TestStep[] = draft ? (draft.steps ?? []) : testCase.steps
  const startElements = elements.filter((o) => o.startPage)

  function patch(fields: Partial<EditTestCase>) {
    if (draft && onChange) onChange({ ...draft, ...fields })
  }

  function addStep() {
    patch({ steps: [...steps, { action: 'click', target: elements[0]?.ref ?? null, value: null }] })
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

      {(editing || preconditions.length > 0) && (
        <>
          <h5>Preconditions</h5>
          <ul className="plan-checks">
            {preconditions.map((item, i) => (
              <CheckRow
                key={i}
                item={item}
                label={`precondition ${i + 1} of case ${number}`}
                allowNone
                elements={startElements}
                onChange={editing ? (next) => patch({ preconditions: replaced(preconditions, i, next) }) : undefined}
                onRemove={editing ? () => patch({ preconditions: removed(preconditions, i) }) : undefined}
              />
            ))}
          </ul>
          {editing && (
            <button
              type="button"
              className="btn btn-small"
              aria-label={`Add precondition to case ${number}`}
              onClick={() => patch({ preconditions: [...preconditions, newCheck(startElements)] })}
            >
              Add precondition
            </button>
          )}
        </>
      )}

      <h5>Steps</h5>
      <ol className="plan-steps">
        {editing
          ? steps.map((step, i) => (
              <StepEditor
                key={i}
                step={step}
                label={`step ${i + 1} of case ${number}`}
                elements={elements}
                onChange={(next) => patch({ steps: replaced(steps, i, next) })}
                onMoveUp={i > 0 ? () => patch({ steps: swapped(steps, i, i - 1) }) : undefined}
                onMoveDown={i < steps.length - 1 ? () => patch({ steps: swapped(steps, i, i + 1) }) : undefined}
                onRemove={() => patch({ steps: removed(steps, i) })}
              />
            ))
          : steps.map((step, i) => (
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
      {editing && (
        <button type="button" className="btn btn-small" aria-label={`Add step to case ${number}`} onClick={addStep}>
          Add step
        </button>
      )}

      <h5>Expected</h5>
      <ul className="plan-checks">
        {expected.map((item, i) => (
          <CheckRow
            key={i}
            item={item}
            label={`expected result ${i + 1} of case ${number}`}
            allowNone={false}
            elements={elements}
            onChange={editing ? (next) => patch({ expected: replaced(expected, i, next) }) : undefined}
            onRemove={editing ? () => patch({ expected: removed(expected, i) }) : undefined}
          />
        ))}
      </ul>
      {editing && (
        <button
          type="button"
          className="btn btn-small"
          aria-label={`Add expected result to case ${number}`}
          onClick={() => patch({ expected: [...expected, newCheck(elements)] })}
        >
          Add expected result
        </button>
      )}
    </li>
  )
}
