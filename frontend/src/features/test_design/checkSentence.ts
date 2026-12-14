// Story 5.6: the check that will run, in plain words, so a description can never hide a wrong check.
import type { EditPrecondition, ExpectedResult, FindingRef, Precondition } from '../../api/types'
import { findingName } from '../inspection/findingText'
import { resolveRef, useFindingLinks } from '../assistant/findingLinks'

export type CheckItem = Precondition | ExpectedResult | EditPrecondition
export type CheckKind = NonNullable<CheckItem['check']>

/** Checks that compare against `value`; the others are state checks. */
export const VALUE_CHECKS: readonly CheckKind[] = ['text_contains', 'value_equals', 'attribute_equals', 'url_contains']

export const CHECK_KINDS: readonly CheckKind[] = [
  'visible',
  'hidden',
  'enabled',
  'disabled',
  'checked',
  'unchecked',
  'text_contains',
  'value_equals',
  'attribute_equals',
  'url_contains',
]

const quoted = (value: string | null | undefined) => `“${value ?? ''}”`

/** e.g. "Username is visible", "Username has the value “user”", "the page URL contains “/login”". */
export function checkSentence(item: Pick<CheckItem, 'check' | 'attribute' | 'value' | 'target'>, targetName?: string): string {
  const t = item.target ? (targetName ?? item.target.finding_id) : 'the page'
  // An untargeted visible/hidden check is about text on the page (rendered as get_by_text(value));
  // without a value there is nothing to look for, so say so instead of "the page is visible".
  if (!item.target && (item.check === 'visible' || item.check === 'hidden')) {
    const state = item.check === 'visible' ? 'is visible on the page' : 'is not visible on the page'
    return item.value
      ? `the text ${quoted(item.value)} ${state}`
      : `an element that wasn't inspected ${state} (no text given to look for)`
  }
  switch (item.check) {
    case null:
    case undefined:
      return 'not checked automatically (note)'
    case 'visible':
      return `${t} is visible`
    case 'hidden':
      return `${t} is hidden`
    case 'enabled':
      return `${t} is enabled`
    case 'disabled':
      return `${t} is disabled`
    case 'checked':
      return `${t} is checked`
    case 'unchecked':
      return `${t} is not checked`
    case 'text_contains':
      return `${t} contains the text ${quoted(item.value)}`
    case 'value_equals':
      return `${t} has the value ${quoted(item.value)}`
    case 'attribute_equals':
      return `${t} has ${item.attribute ?? '?'}=${quoted(item.value)}`
    case 'url_contains':
      return `the page URL contains ${quoted(item.value)}`
  }
}

/** The name FindingLink would show for a target (without its "#n"), else the finding_id. */
export function useTargetName(ref: FindingRef | null | undefined): string | undefined {
  const ctx = useFindingLinks()
  if (!ref) return undefined
  const resolved = resolveRef(ctx, ref)
  return resolved.finding ? findingName(resolved.finding) : ref.finding_id
}
