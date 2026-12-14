import { describe, expect, it } from 'vitest'
import { checkSentence } from './checkSentence'

const target = { inspection_id: 'ins_1', finding_id: 'f_001' }
const item = (check: Parameters<typeof checkSentence>[0]['check'], value: string | null = null, attribute: string | null = null) => ({
  check,
  value,
  attribute,
  target,
})

describe('checkSentence', () => {
  it.each([
    ['visible', null, null, 'Username is visible'],
    ['hidden', null, null, 'Username is hidden'],
    ['enabled', null, null, 'Username is enabled'],
    ['disabled', null, null, 'Username is disabled'],
    ['checked', null, null, 'Username is checked'],
    ['unchecked', null, null, 'Username is not checked'],
    ['text_contains', 'user', null, 'Username contains the text “user”'],
    ['value_equals', '', null, 'Username has the value “”'],
    ['attribute_equals', 'email', 'type', 'Username has type=“email”'],
  ] as const)('%s', (check, value, attribute, sentence) => {
    expect(checkSentence(item(check, value, attribute), 'Username')).toBe(sentence)
  })

  it('url_contains names the page URL', () => {
    expect(checkSentence({ check: 'url_contains', value: '/home', attribute: null, target: null })).toBe(
      'the page URL contains “/home”',
    )
  })

  it('an untargeted check is about the page; an unnamed target falls back to its finding_id', () => {
    expect(checkSentence({ check: 'text_contains', value: 'Welcome', attribute: null, target: null })).toBe(
      'the page contains the text “Welcome”',
    )
    expect(checkSentence(item('visible'))).toBe('f_001 is visible')
  })

  it('an untargeted visible/hidden check is about text on the page, or says no text was given', () => {
    const untargeted = (check: 'visible' | 'hidden', value: string | null) => ({ check, value, attribute: null, target: null })
    expect(checkSentence(untargeted('visible', 'Invalid password'))).toBe('the text “Invalid password” is visible on the page')
    expect(checkSentence(untargeted('hidden', 'Error'))).toBe('the text “Error” is not visible on the page')
    expect(checkSentence(untargeted('visible', null))).toBe(
      "an element that wasn't inspected is visible on the page (no text given to look for)",
    )
  })

  it('a precondition without a check is a note', () => {
    expect(checkSentence({ check: null, value: null, attribute: null, target: null })).toBe('not checked automatically (note)')
  })
})
