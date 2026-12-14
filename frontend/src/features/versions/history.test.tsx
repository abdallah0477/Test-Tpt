// Story 9.4: the History view of the Test plan and Code panels, one test per I/O matrix row, against
// an in-memory backend that follows the test_design, codegen and versions routes.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type {
  DiffLine,
  FileDiff,
  Finding,
  Session,
  SessionUsage,
  TestCodeVersion,
  TestPlanVersion,
  VersionInfo,
} from '../../api/types'
import { FakeEventSource } from '../../test/fakeEventSource'
import { FindingLinks } from '../assistant/findingLinks'
import { TestPlanPanel } from '../test_design/TestPlanPanel'
import { UsagePanel } from '../usage/UsagePanel'
import { foldUnchanged } from './diffRows'

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const failure = (status: number, code: string, message: string, details: unknown = null) =>
  json(status, { error: { code, message, details } })

const finding: Finding = {
  finding_id: 'f_001',
  tag: 'input',
  type: 'email',
  role: 'textbox',
  accessible_name: 'Email',
  visibility: 'visible',
  fingerprint: { tag: 'input' },
  locators: [
    { strategy: 'label', args: { text: 'Email' }, expr: 'get_by_label("Email")', match_count: 1, rank: 1, reliability: 'High' },
  ],
}

const session: Session = { session_id: 'ses_1', rev: 1, goals: [], clarification: [], actionable: true }
const TARGET = { inspection_id: 'ins_1', finding_id: 'f_001' }

interface Stored<T> {
  value: T
  created_by: string
  restored_from: number | null
  gates: string[]
}

function planContent(title: string): TestPlanVersion['content'] {
  return {
    inspection_id: 'ins_1',
    goal: 'test the login form',
    cases: [
      {
        tc_id: 'tc_1',
        title,
        purpose: 'Checks the form',
        preconditions: [],
        steps: [{ action: 'fill', target: TARGET, value: 'a@b.c' }],
        expected: [
          { target: null, description: 'error message', check: 'visible', attribute: null, value: null, basis: 'tester_confirmed' },
        ],
      },
    ],
  }
}

function codeContent(strategy: 'label' | 'css'): TestCodeVersion['content'] {
  return {
    tp_id: 'tp_1',
    plan_version: 1,
    inspection_id: 'ins_1',
    page_objects: [
      {
        class_name: 'LoginPage',
        module: 'login_page',
        url: 'http://site.test/login',
        members: [
          {
            name: 'email',
            finding: TARGET,
            strategy,
            args: strategy === 'label' ? { text: 'Email' } : { selector: '#email' },
            swapped: false,
            broken: false,
          },
        ],
      },
    ],
    cases: [],
  }
}

const HEADER = Array.from({ length: 12 }, (_, i) => `# line ${i + 1}`).join('\n')

function filesOf(content: TestCodeVersion['content']): TestCodeVersion['files'] {
  const member = content.page_objects[0].members![0]
  const expr = member.strategy === 'label' ? 'self.page.get_by_label("Email")' : 'self.page.locator("#email")'
  return [
    { path: 'pages/login_page.py', text: `${HEADER}\nclass LoginPage:\n    def email(self):\n        return ${expr}\n` },
    { path: 'tests/test_login_page.py', text: 'def test_submit(page):\n    pass\n' },
  ]
}

interface Backend {
  calls: { method: string; path: string; body: unknown; headers: Record<string, string> }[]
  plans: Stored<TestPlanVersion['content']>[]
  codes: Stored<TestCodeVersion['content']>[]
}

let backend: Backend

const sha = (value: unknown) => JSON.stringify(value)

function planVersion(n: number): TestPlanVersion {
  const stored = backend.plans[n - 1]
  return {
    tp_id: 'tp_1',
    version: n,
    versions: backend.plans.map((_, i) => i + 1),
    session_id: 'ses_1',
    created_at: '2026-12-14T10:00:00Z',
    created_by: stored.created_by,
    derived_from: [],
    restored_from: stored.restored_from,
    content_sha256: sha(stored.value),
    content: stored.value,
    approved: stored.gates.includes('G1'),
    unrenderable: [],
  }
}

function codeVersion(n: number): TestCodeVersion {
  const stored = backend.codes[n - 1]
  return {
    code_id: 'code_1',
    version: n,
    versions: backend.codes.map((_, i) => i + 1),
    session_id: 'ses_1',
    created_at: '2026-12-14T10:00:00Z',
    created_by: stored.created_by,
    derived_from: [{ kind: 'test_plan', id: 'tp_1', version: 1 }],
    restored_from: stored.restored_from,
    content_sha256: sha(stored.value),
    content: stored.value,
    files: filesOf(stored.value),
    warnings: [],
    changed: false,
    approved: stored.gates.includes('G2'),
  }
}

/** A naive line diff (common prefix and suffix, the middle removed then added): enough for these tests. */
function diffFile(path: string, before: string | null, after: string | null): FileDiff {
  const a = before === null ? [] : before.split('\n')
  const b = after === null ? [] : after.split('\n')
  let start = 0
  while (start < a.length && start < b.length && a[start] === b[start]) start += 1
  let end = 0
  while (end < a.length - start && end < b.length - start && a[a.length - 1 - end] === b[b.length - 1 - end]) end += 1
  const lines: DiffLine[] = [
    ...a.slice(0, start).map((text, i) => ({ op: 'same' as const, text, old_line: i + 1, new_line: i + 1 })),
    ...a.slice(start, a.length - end).map((text, i) => ({ op: 'removed' as const, text, old_line: start + i + 1, new_line: null })),
    ...b.slice(start, b.length - end).map((text, i) => ({ op: 'added' as const, text, old_line: null, new_line: start + i + 1 })),
    ...a.slice(a.length - end).map((text, i) => ({
      op: 'same' as const,
      text,
      old_line: a.length - end + i + 1,
      new_line: b.length - end + i + 1,
    })),
  ]
  const added = lines.filter((l) => l.op === 'added').length
  const removed = lines.filter((l) => l.op === 'removed').length
  const status = before === null ? 'added' : after === null ? 'removed' : added + removed > 0 ? 'modified' : 'same'
  return { path, status, added, removed, lines }
}

function textFiles(kind: string, n: number): Map<string, string> {
  if (kind === 'test_plan') return new Map([['plan.json', JSON.stringify(backend.plans[n - 1].value, null, 2)]])
  return new Map(filesOf(backend.codes[n - 1].value).map((f) => [f.path, f.text]))
}

function infoOf(stored: Stored<unknown>, n: number, kind: string): VersionInfo {
  return {
    version: n,
    created_at: '2026-12-14T10:00:00Z',
    created_by: stored.created_by,
    derived_from: kind === 'test_code' ? [{ kind: 'test_plan', id: 'tp_1', version: 1 }] : [],
    restored_from: stored.restored_from,
    content_sha256: sha(stored.value),
    approvals: stored.gates.map((gate) => ({ gate: gate as VersionInfo['approvals'][number]['gate'], approved_at: '2026-12-14T11:00:00Z' })),
  }
}

function fetchMock(input: string, init?: RequestInit) {
  const method = init?.method ?? 'GET'
  const headers = (init?.headers as Record<string, string>) ?? {}
  const body = init?.body ? JSON.parse(init.body as string) : undefined
  const [full, query] = input.split('?')
  const path = full.replace('/api/v1', '')
  const params = new URLSearchParams(query ?? '')
  backend.calls.push({ method, path, body, headers })
  const ok = (value: unknown, status = 200) => Promise.resolve(json(status, value))

  const versionRoute = path.match(/^\/versions\/(test_plan|test_code)\/(tp_1|code_1)(\/diff|\/restore)?$/)
  if (versionRoute) {
    const [, kind, id, action] = versionRoute
    const store = kind === 'test_plan' ? backend.plans : backend.codes
    if (!action) {
      return ok({ kind, id, session_id: 'ses_1', versions: store.map((s, i) => infoOf(s, i + 1, kind)) })
    }
    if (action === '/diff') {
      const from = Number(params.get('from'))
      const to = Number(params.get('to'))
      const old = textFiles(kind, from)
      const next = textFiles(kind, to)
      const paths = [...new Set([...old.keys(), ...next.keys()])].sort()
      const files = paths.map((p) => diffFile(p, old.get(p) ?? null, next.get(p) ?? null))
      return ok({
        kind,
        id,
        from_version: from,
        to_version: to,
        from_sha256: sha(store[from - 1].value),
        to_sha256: sha(store[to - 1].value),
        identical: sha(store[from - 1].value) === sha(store[to - 1].value),
        added: files.reduce((n, f) => n + f.added, 0),
        removed: files.reduce((n, f) => n + f.removed, 0),
        files,
      })
    }
    if (headers['If-Match'] !== String(store.length)) {
      return Promise.resolve(
        failure(409, 'version_conflict', `the ${kind} changed since this restore was based on it`, { latest_version: store.length }),
      )
    }
    const source = store[body.version - 1]
    store.push({ value: source.value as never, created_by: 'tester', restored_from: body.version, gates: [] })
    return ok({ ...infoOf(store[store.length - 1], store.length, kind), changed: true }, 201)
  }

  switch (`${method} ${path}`) {
    case 'GET /test_design/plans':
      return ok([
        {
          tp_id: 'tp_1',
          latest_version: backend.plans.length,
          created_at: '2026-12-14T10:00:00Z',
          inspection_id: 'ins_1',
          goal: 'g',
          case_count: 1,
          assumption_count: 0,
        },
      ])
    case 'GET /test_design/plans/tp_1':
      return ok(planVersion(Number(params.get('version') ?? backend.plans.length)))
    case 'GET /test_design/plans/tp_1/clarification':
      return ok([])
    case 'GET /codegen/code':
      return ok(backend.codes.length > 0 ? [codeVersion(backend.codes.length)] : [])
    case 'GET /codegen/code/code_1':
      return ok(codeVersion(Number(params.get('version'))))
    case 'GET /codegen/code/code_1/validation':
      return ok({ version: Number(params.get('version')), static: null, live: null })
  }
  return Promise.resolve(failure(404, 'not_found', `${method} ${path}`))
}

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <FindingLinks.Provider value={{ inspectionId: 'ins_1', findings: [finding], openFinding: () => {} }}>
        <TestPlanPanel session={session} inspectionId="ins_1" scopeCount={1} />
      </FindingLinks.Provider>
    </QueryClientProvider>,
  )
}

const planPanel = () => within(screen.getByRole('region', { name: 'Test plan' }))
const codePanel = () => within(screen.getByRole('region', { name: 'Code' }))
const history = (noun: 'plan' | 'code') => within(screen.getByRole('region', { name: `History of the ${noun}` }))
const btn = (scope: ReturnType<typeof within>, name: string | RegExp) => scope.getByRole('button', { name }) as HTMLButtonElement
const linesOf = (op: string) => [...document.querySelectorAll(`.diff-line[data-op="${op}"]`)].map((li) => li.textContent ?? '')

async function openHistory(noun: 'plan' | 'code') {
  const panel = noun === 'plan' ? planPanel : codePanel
  await waitFor(() => expect(panel().getByRole('button', { name: 'History' })).toBeTruthy())
  fireEvent.click(btn(panel(), 'History'))
  await waitFor(() => expect(history(noun).getByRole('list', { name: 'Versions' })).toBeTruthy())
}

beforeEach(() => {
  backend = {
    calls: [],
    plans: [{ value: planContent('Submit with a valid email'), created_by: 'test_design', restored_from: null, gates: ['G1'] }],
    codes: [],
  }
  vi.stubGlobal('fetch', vi.fn(fetchMock))
  vi.stubGlobal('EventSource', FakeEventSource)
  FakeEventSource.instances = []
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('foldUnchanged', () => {
  it('keeps three lines of context around a change and folds the rest', () => {
    const same = (n: number): DiffLine => ({ op: 'same', text: `s${n}`, old_line: n, new_line: n })
    const lines = [...Array.from({ length: 10 }, (_, i) => same(i + 1)), { op: 'added' as const, text: 'new', old_line: null, new_line: 11 }]
    const rows = foldUnchanged([...lines, ...Array.from({ length: 10 }, (_, i) => same(i + 12))])
    expect(rows.map((r) => (r.kind === 'fold' ? `fold:${r.lines.length}` : r.line.text))).toEqual([
      'fold:7', 's8', 's9', 's10', 'new', 's12', 's13', 's14', 'fold:7',
    ])
  })
})

describe('History panel', () => {
  it('One version only: the list, but no compare or restore controls', async () => {
    renderPanel()
    await openHistory('plan')
    const panel = history('plan')
    expect(panel.getByText(/Only one version so far/)).toBeTruthy()
    expect(panel.queryByRole('button', { name: 'Restore as new version' })).toBeNull()
    expect(panel.queryByLabelText('From')).toBeNull()
    expect(panel.queryByLabelText('To')).toBeNull()
    expect(within(panel.getByRole('listitem', { name: 'Version 1' })).getByText('G1')).toBeTruthy()
  })

  it('Compare plan versions: v1 -> v2 by default, changed lines marked, unchanged ones folded', async () => {
    backend.plans.push({ value: planContent('Submit with a wrong email'), created_by: 'tester', restored_from: null, gates: [] })
    renderPanel()
    await openHistory('plan')
    const panel = history('plan')
    expect((panel.getByLabelText('From') as HTMLSelectElement).value).toBe('1')
    expect((panel.getByLabelText('To') as HTMLSelectElement).value).toBe('2')
    await waitFor(() => expect(linesOf('added')).toHaveLength(1))
    expect(linesOf('added')[0]).toMatch(/^\+.*"title": "Submit with a wrong email"/)
    expect(linesOf('removed')[0]).toMatch(/^−.*"title": "Submit with a valid email"/)
    expect(panel.getByText(/1 line added, 1 line removed/)).toBeTruthy()

    // the unchanged lines are folded; showing them adds them back
    const fold = panel.getAllByRole('button', { name: /Show \d+ unchanged lines/ })[0]
    const before = linesOf('same').length
    fireEvent.click(fold)
    expect(linesOf('same').length).toBeGreaterThan(before)

    // only v2 is approved-less; v1 shows G1
    expect(within(panel.getByRole('listitem', { name: 'Version 1' })).getByText('G1')).toBeTruthy()
    expect(within(panel.getByRole('listitem', { name: 'Version 2' })).queryByText('G1')).toBeNull()

    fireEvent.change(panel.getByLabelText('To'), { target: { value: '1' } })
    await waitFor(() => expect(panel.getByText('These versions are identical.')).toBeTruthy())
  })

  it('Restore a plan: confirm -> new latest shown, not approved, Approve (G1) enabled', async () => {
    backend.plans.push({ value: planContent('Submit with a wrong email'), created_by: 'tester', restored_from: null, gates: ['G1'] })
    renderPanel()
    await waitFor(() => expect(planPanel().getByText('Approved (G1)')).toBeTruthy())
    await openHistory('plan')
    const panel = history('plan')
    const v1 = within(panel.getByRole('listitem', { name: 'Version 1' }))
    expect(within(panel.getByRole('listitem', { name: 'Version 2' })).queryByRole('button', { name: 'Restore as new version' })).toBeNull()
    fireEvent.click(btn(v1, 'Restore as new version'))
    expect(v1.getByRole('group').textContent).toMatch(/Restore v1 as a new version v3\?.*approved \(G1\) again/)
    fireEvent.click(btn(v1, 'Restore v1'))

    await waitFor(() => expect(within(panel.getByRole('listitem', { name: 'Version 3' })).getByText(/restored from v1/)).toBeTruthy())
    const restore = backend.calls.find((c) => c.path === '/versions/test_plan/tp_1/restore')!
    expect(restore.headers['If-Match']).toBe('2')
    expect(restore.body).toEqual({ version: 1 })

    const picker = planPanel().getByLabelText('Version') as HTMLSelectElement
    await waitFor(() => expect(picker.value).toBe('3'))
    expect(picker.selectedOptions[0].textContent).toBe('v3 (latest)')
    await waitFor(() => expect(planPanel().queryByText('Approved (G1)')).toBeNull())
    expect(planPanel().getByText('Submit with a valid email')).toBeTruthy()
    expect(btn(planPanel(), 'Approve (G1)').disabled).toBe(false)
    expect(panel.getByText(/Restored v1 as v3, now the latest version/)).toBeTruthy()
  })

  it('Restore code: confirm says it must be checked again -> new latest shown, not approved', async () => {
    backend.codes = [
      { value: codeContent('label'), created_by: 'codegen', restored_from: null, gates: [] },
      { value: codeContent('css'), created_by: 'tester', restored_from: null, gates: ['G2', 'G3'] },
    ]
    renderPanel()
    await waitFor(() => expect(codePanel().getByText('Code version 2 approved (G2)')).toBeTruthy())
    await openHistory('code')
    const panel = history('code')
    const v2 = within(panel.getByRole('listitem', { name: 'Version 2' }))
    expect(v2.getByText('G2')).toBeTruthy()
    expect(v2.getByText('G3')).toBeTruthy()
    expect(v2.getByText(/from plan v1/)).toBeTruthy()

    // one block per file, only the changed one open
    await waitFor(() => expect(document.querySelectorAll('details.diff-file')).toHaveLength(2))
    const [page, tests] = [...document.querySelectorAll('details.diff-file')] as HTMLDetailsElement[]
    expect(page.open).toBe(true)
    expect(tests.open).toBe(false)
    expect(linesOf('added')[0]).toMatch(/locator\("#email"\)/)

    const v1 = within(panel.getByRole('listitem', { name: 'Version 1' }))
    fireEvent.click(btn(v1, 'Restore as new version'))
    expect(v1.getByRole('group').textContent).toMatch(/checked \(validated and verified\) and approved \(G2\) again/)
    fireEvent.click(btn(v1, 'Restore v1'))

    const picker = codePanel().getByLabelText('Code version') as HTMLSelectElement
    await waitFor(() => expect(picker.value).toBe('3'))
    expect(picker.selectedOptions[0].textContent).toBe('v3 (latest)')
    expect(codePanel().queryByText(/^Code version \d+ approved \(G2\)$/)).toBeNull()
    expect(btn(codePanel(), 'Validate').disabled).toBe(false)
    // no check results yet: G2 waits for them
    expect(btn(codePanel(), 'Approve (G2)').disabled).toBe(true)
    expect(backend.calls.find((c) => c.path === '/versions/test_code/code_1/restore')!.headers['If-Match']).toBe('2')
  })

  it('Stale restore: another tab restored first -> 409 shown, history and plan reloaded', async () => {
    backend.plans.push({ value: planContent('Submit with a wrong email'), created_by: 'tester', restored_from: null, gates: [] })
    renderPanel()
    await openHistory('plan')
    const panel = history('plan')
    // another tab restores v1 meanwhile
    backend.plans.push({ value: backend.plans[0].value, created_by: 'tester', restored_from: 1, gates: [] })
    const v1 = within(panel.getByRole('listitem', { name: 'Version 1' }))
    fireEvent.click(btn(v1, 'Restore as new version'))
    fireEvent.click(btn(v1, 'Restore v1'))

    await waitFor(() => expect(panel.getByRole('alert').textContent).toMatch(/changed in another tab.*reloaded/))
    await waitFor(() => expect(panel.getByRole('listitem', { name: 'Version 3' })).toBeTruthy())
    expect(backend.plans).toHaveLength(3) // nothing written by this tab
    const picker = planPanel().getByLabelText('Version') as HTMLSelectElement
    await waitFor(() => expect(picker.value).toBe('3'))
  })
})

describe('Usage panel averages', () => {
  it('shows the session average with its call count, then one line per page, reused calls separate', async () => {
    const usage: SessionUsage = {
      session_id: 'ses_1',
      records: [],
      responses: [],
      total_calls: 3,
      total_tokens: 1200,
      total_response_ms: 6000,
      averages: {
        session: { inspection_id: null, url: null, calls: 3, mean_ms: 2000, calls_without_time: 0, reused_calls: 1, load_calls: 0, mean_load_ms: null },
        pages: [
          { inspection_id: 'ins_1', url: 'http://site.test/login', calls: 2, mean_ms: 2500, calls_without_time: 0, reused_calls: 1, load_calls: 0, mean_load_ms: null },
          { inspection_id: 'ins_2', url: 'http://site.test/search', calls: 1, mean_ms: 1000, calls_without_time: 0, reused_calls: 0, load_calls: 0, mean_load_ms: null },
        ],
      },
    }
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(json(200, usage))))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={client}>
        <UsagePanel sessionId="ses_1" />
      </QueryClientProvider>,
    )
    await waitFor(() => expect(screen.getByText('Average model response time')).toBeTruthy())
    expect(screen.getByText(/^Session:/).textContent).toBe('Session: 2.0 s · 3 calls (+1 reused call, not counted)')
    const pages = within(screen.getByRole('list', { name: 'Average per page' })).getAllByRole('listitem')
    expect(pages.map((li) => li.textContent)).toEqual([
      'http://site.test/login2.5 s · 2 calls (+1 reused call, not counted)',
      'http://site.test/search1.0 s · 1 call',
    ])
  })
})
