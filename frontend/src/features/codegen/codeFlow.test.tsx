// Story 6.6: the Code panel, one test per I/O matrix row, rendered below the Test plan panel
// against an in-memory backend that follows the codegen and test_design routes.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type {
  Finding,
  PlanClarificationTurn,
  Session,
  TestCodeVersion,
  TestPlanVersion,
  ValidationRecord,
} from '../../api/types'
import { FakeEventSource } from '../../test/fakeEventSource'
import { FindingLinks } from '../assistant/findingLinks'
import { CodePanel } from './CodePanel'
import { TestPlanPanel } from '../test_design/TestPlanPanel'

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
    { strategy: 'css', args: { selector: '#email' }, expr: 'locator("#email")', match_count: 1, rank: 2, reliability: 'Medium' },
  ],
}

const session: Session = { session_id: 'ses_1', rev: 1, goals: [], clarification: [], actionable: true }

const TARGET = { inspection_id: 'ins_1', finding_id: 'f_001' }

function planOf(version: number, approved: boolean, unrenderable: TestPlanVersion['unrenderable'] = []): TestPlanVersion {
  return {
    tp_id: 'tp_1',
    version,
    versions: Array.from({ length: version }, (_, i) => i + 1),
    session_id: 'ses_1',
    created_at: '2026-12-14T10:00:00Z',
    created_by: 'tester',
    derived_from: [],
    restored_from: null,
    content_sha256: `plan_v${version}`,
    content: {
      inspection_id: 'ins_1',
      goal: 'test the login form',
      cases: [
        {
          tc_id: 'tc_1',
          title: 'Submit with a valid email',
          purpose: 'Checks the form',
          preconditions: [],
          steps: [{ action: 'fill', target: TARGET, value: 'a@b.c' }],
          expected: [
            { target: null, description: 'error message', check: 'visible', attribute: null, value: null, basis: 'tester_confirmed' },
          ],
        },
      ],
    },
    approved,
    unrenderable,
  }
}

const PAGE_FILE = 'class LoginPage:\n\n    @property\n    def email(self):\n        return self.page.get_by_label("Email")\n'

function codeOf(version: number, strategy: 'label' | 'css' = 'label', planVersion = 1): TestCodeVersion {
  return {
    code_id: 'code_1',
    version,
    versions: Array.from({ length: version }, (_, i) => i + 1),
    session_id: 'ses_1',
    created_at: '2026-12-14T10:00:00Z',
    created_by: 'codegen',
    derived_from: [],
    restored_from: null,
    content_sha256: `code_v${version}`,
    content: {
      tp_id: 'tp_1',
      plan_version: planVersion,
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
    },
    files: [
      { path: 'pages/login_page.py', text: PAGE_FILE },
      { path: 'tests/test_login_page.py', text: 'def test_submit(page):\n    pass\n' },
    ],
    warnings: [],
    changed: false,
    approved: false,
  }
}

function recordOf(version: number, kind: 'static' | 'live', extra: Partial<ValidationRecord> = {}): ValidationRecord {
  return {
    code_id: 'code_1',
    version,
    content_sha256: `code_v${version}`,
    kind,
    passed: true,
    problems: [],
    checked_at: '2026-12-14T10:00:00Z',
    counts: kind === 'live' ? [{ member: 'email', match_count: 1 }] : null,
    final_url: kind === 'live' ? 'http://site.test/login' : null,
    browser_ms: kind === 'live' ? 1234 : null,
    ...extra,
  }
}

interface Backend {
  calls: { method: string; path: string; body: unknown; headers: Record<string, string> }[]
  plan: TestPlanVersion
  turns: PlanClarificationTurn[]
  codes: TestCodeVersion[]
  records: ValidationRecord[]
  /** What the next verify job finds; recorded when the POST is accepted. */
  liveCount: number
  nextError: { route: string; response: Response } | null
}

let backend: Backend

function fetchMock(input: string, init?: RequestInit) {
  const method = init?.method ?? 'GET'
  const headers = (init?.headers as Record<string, string>) ?? {}
  const body = init?.body ? JSON.parse(init.body as string) : undefined
  const [full, query] = input.split('?')
  const path = full.replace('/api/v1', '')
  const version = Number(new URLSearchParams(query ?? '').get('version') ?? 0)
  backend.calls.push({ method, path, body, headers })
  const route = `${method} ${path}`
  if (backend.nextError?.route === route) {
    const { response } = backend.nextError
    backend.nextError = null
    return Promise.resolve(response)
  }
  const latest = backend.codes[backend.codes.length - 1]
  const ok = (value: unknown, status = 200) => Promise.resolve(json(status, value))

  switch (route) {
    case 'GET /test_design/plans':
      return ok([
        {
          tp_id: 'tp_1',
          latest_version: backend.plan.version,
          created_at: backend.plan.created_at,
          inspection_id: 'ins_1',
          goal: 'g',
          case_count: 1,
          assumption_count: 0,
        },
      ])
    case 'GET /test_design/plans/tp_1':
      return ok(backend.plan)
    case 'GET /test_design/plans/tp_1/clarification':
      return ok(backend.turns)
    case 'POST /test_design/plans/tp_1/clarify':
      // the not-renderable path stores the turn itself
      backend.turns.push({
        clr_id: 'clr_1',
        tc_id: 'tc_1',
        path: 'expected[0]',
        reason: 'not_renderable',
        target: null,
        question: 'What exact text does the page show?',
        answer: null,
        skipped: false,
        asked_at: '2026-12-14T10:00:00Z',
      })
      return ok({ job_id: 'resp_clr1' }, 202)
    case 'POST /test_design/plans/tp_1/clarification/clr_1/answer':
      backend.turns[0].answer = body.text
      backend.plan = planOf(backend.plan.version + 1, false)
      return ok({ ...backend.plan, changed: true })
    case 'POST /test_design/plans/tp_1/approve':
      backend.plan = { ...backend.plan, approved: true }
      return ok({
        gate: 'G1',
        session_id: 'ses_1',
        target: { kind: 'test_plan', id: 'tp_1', version: body.version },
        content_sha256: body.content_sha256,
        approved_at: '2026-12-14T11:00:00Z',
      })
    case 'GET /codegen/code':
      return ok(latest ? [latest] : [])
    case 'POST /codegen/code': {
      const created = { ...codeOf(backend.codes.length + 1, 'label', body.version), changed: true }
      backend.codes.push(created)
      backend.records.push(recordOf(created.version, 'static'))
      return ok(created, 201)
    }
    case 'GET /codegen/code/code_1':
      return ok(backend.codes[version - 1])
    case 'GET /codegen/code/code_1/validation': {
      const last = (kind: string) =>
        backend.records.filter((r) => r.version === version && r.kind === kind).at(-1) ?? null
      return ok({ version, static: last('static'), live: last('live') })
    }
    case 'POST /codegen/code/code_1/validate': {
      const record = recordOf(body.version, 'static')
      backend.records.push(record)
      return ok(record)
    }
    case 'POST /codegen/code/code_1/verify': {
      const count = backend.liveCount
      backend.records.push(
        recordOf(body.version, 'live', {
          counts: [{ member: 'email', match_count: count }],
          passed: count === 1,
          problems:
            count === 1
              ? []
              : [
                  {
                    file: 'pages/login_page.py',
                    line: 4,
                    rule: 'locator_live',
                    member: 'email',
                    message: `email matched ${count} elements on the live page, not exactly 1.`,
                  },
                ],
        }),
      )
      return ok({ job_id: 'vfy_1' }, 202)
    }
    case 'PUT /codegen/code/code_1/members/email': {
      const next = { ...codeOf(latest.version + 1, body.strategy), created_by: 'tester', changed: true }
      backend.codes.push(next)
      return ok(next)
    }
    case 'POST /codegen/code/code_1/approve':
      latest.approved = true
      return ok({
        gate: 'G2',
        session_id: 'ses_1',
        target: { kind: 'test_code', id: 'code_1', version: body.version },
        content_sha256: body.content_sha256,
        approved_at: '2026-12-14T12:00:00Z',
      })
  }
  return Promise.resolve(failure(404, 'not_found', route))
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

/** Sends the last SSE event of a job. */
async function endJob(jobId: string, event: 'job_done' | 'job_failed', data: unknown) {
  await waitFor(() => expect(FakeEventSource.find(jobId)).toBeTruthy())
  act(() =>
    FakeEventSource.find(jobId)!.emit({
      event,
      job_id: jobId,
      step: 'done',
      status: event === 'job_done' ? 'done' : 'failed',
      ts: '2026-12-14T10:05:00Z',
      data,
    }),
  )
}

const verifyDone = () => endJob('vfy_1', 'job_done', { result_kind: 'validation', result_id: 'code_1', result_version: 1 })

const button = (name: string) => screen.getByRole('button', { name }) as HTMLButtonElement
const codePanel = () => within(screen.getByRole('region', { name: 'Code' }))
const found = (text: string | RegExp) => waitFor(() => expect(screen.getByText(text)).toBeTruthy())
const enabled = (name: string) => waitFor(() => expect(button(name).disabled).toBe(false))
const disabled = (name: string) => waitFor(() => expect(button(name).disabled).toBe(true))

/** An approved plan with code version 1 already generated and statically passed. */
function withCode() {
  backend.plan = planOf(1, true)
  backend.codes = [codeOf(1)]
  backend.records = [recordOf(1, 'static')]
}

beforeEach(() => {
  backend = { calls: [], plan: planOf(1, false), turns: [], codes: [], records: [], liveCount: 1, nextError: null }
  vi.stubGlobal('fetch', vi.fn(fetchMock))
  vi.stubGlobal('EventSource', FakeEventSource)
  FakeEventSource.instances = []
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('CodePanel', () => {
  it('Plan not approved: Generate is disabled and says why', async () => {
    renderPanel()
    await found(/Approve version 1 of the test plan \(G1\)/)
    expect(button('Generate code').disabled).toBe(true)
  })

  it('Reload: an approved plan and approved code both still show approved', async () => {
    withCode()
    backend.codes[0].approved = true
    renderPanel()
    await found('Approved (G1)')
    await found('Code version 1 approved (G2)')
  })

  it('Not renderable: the 409 starts the clarification; answering makes a plan version that needs G1', async () => {
    backend.plan = planOf(1, true, [{ tc_id: 'tc_1', path: 'expected[0]' }])
    backend.nextError = {
      route: 'POST /codegen/code',
      response: failure(409, 'not_renderable', "some checks can't be turned into code", {
        items: [{ tc_id: 'tc_1', path: 'expected[0]' }],
      }),
    }
    renderPanel()
    // only an unrenderable check is left: Clarify is still offered
    await enabled('Clarify next check')
    await enabled('Generate code')
    fireEvent.click(button('Generate code'))
    await endJob('resp_clr1', 'job_done', { result_kind: 'clarification_turn', result_id: 'clr_1' })

    await found(/What exact text does the page show/)
    expect(codePanel().getByRole('alert').textContent).toMatch(/not_renderable.*tc_1 expected\[0\]/)
    // the turn is already stored: no response is added as a second turn
    expect(backend.calls.some((c) => c.method === 'POST' && c.path === '/test_design/plans/tp_1/clarification')).toBe(false)

    fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'Invalid password' } })
    fireEvent.click(button('Answer'))
    await found(/Approve version 2 of the test plan \(G1\)/)
    expect(button('Generate code').disabled).toBe(true)
    expect(screen.queryByText('Approved (G1)')).toBeNull()
    expect(codePanel().queryByRole('alert')).toBeNull() // the refusal was about version 1
  })

  it('Happy path: approve the plan, generate, validate, verify and approve, with counts per member', async () => {
    renderPanel()
    await enabled('Approve (G1)')
    fireEvent.click(button('Approve (G1)'))
    await enabled('Generate code')
    fireEvent.click(button('Generate code'))

    await found('Static check: passed')
    expect(screen.getByText('Live check: not run')).toBeTruthy()
    expect(button('Approve (G2)').disabled).toBe(true)
    expect(screen.getByRole('tab', { name: 'pages/login_page.py' }).getAttribute('aria-selected')).toBe('true')
    fireEvent.click(screen.getByRole('tab', { name: 'tests/test_login_page.py' }))
    expect(screen.getByText('def test_submit(page):')).toBeTruthy()

    await enabled('Validate')
    fireEvent.click(button('Validate'))
    await enabled('Verify on page')
    expect(backend.calls.some((c) => c.path === '/codegen/code/code_1/validate')).toBe(true)

    fireEvent.click(button('Verify on page'))
    await verifyDone()
    await found('Live check: passed')
    expect(screen.getByText('Browser time: 1.2 s')).toBeTruthy()
    const row = screen.getByRole('row', { name: /email/ })
    const cells = within(row).getAllByRole('cell')
    expect(cells[1].textContent).toBe('get_by_label("Email")')
    expect([cells[2].textContent, cells[3].textContent]).toEqual(['1', '1'])
    expect(within(row).getByRole('button', { name: /Open finding 1/ })).toBeTruthy()
    expect(screen.queryByText(/model time|tokens/i)).toBeNull()

    await enabled('Approve (G2)')
    fireEvent.click(button('Approve (G2)'))
    await found('Code version 1 approved (G2)')
    const approve = backend.calls.find((c) => c.path === '/codegen/code/code_1/approve')!
    expect(approve.body).toEqual({ version: 1, content_sha256: 'code_v1' })
  })

  it.each([0, 2])('Live failure (%i matches): the problem links to its line and Approve stays locked', async (count) => {
    withCode()
    backend.liveCount = count
    renderPanel()
    await enabled('Verify on page')
    fireEvent.click(screen.getByRole('tab', { name: 'tests/test_login_page.py' }))
    fireEvent.click(button('Verify on page'))
    await verifyDone()

    await found('Live check: failed (1 problem)')
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`pages/login_page.py:4 email matched ${count}`) }))
    expect(screen.getByRole('tab', { name: 'pages/login_page.py' }).getAttribute('aria-selected')).toBe('true')
    const line = document.querySelector('[aria-current="location"]')
    expect(line?.textContent).toBe('4    def email(self):')
    expect(button('Approve (G2)').disabled).toBe(true)
  })

  it('Swap: picking another candidate makes an unchecked, unapproved version', async () => {
    withCode()
    backend.records.push(recordOf(1, 'live'))
    renderPanel()
    await enabled('Approve (G2)')
    fireEvent.change(screen.getByLabelText('Locator for email'), { target: { value: '1' } })

    await found('Static check: not run')
    expect(screen.getByText('Live check: not run')).toBeTruthy()
    expect((screen.getByLabelText('Code version') as HTMLSelectElement).value).toBe('2')
    expect(button('Approve (G2)').disabled).toBe(true)
    const put = backend.calls.find((c) => c.method === 'PUT')!
    expect(put.body).toEqual({ strategy: 'css', args: { selector: '#email' } })
    expect(put.headers['If-Match']).toBe('1')
  })

  it('Swap conflict: a 409 version_conflict reloads and shows the message', async () => {
    withCode()
    renderPanel()
    await enabled('Validate')
    backend.codes.push(codeOf(2)) // written elsewhere
    backend.nextError = {
      route: 'PUT /codegen/code/code_1/members/email',
      response: failure(409, 'version_conflict', 'the code changed since this swap was based on it'),
    }
    fireEvent.change(screen.getByLabelText('Locator for email'), { target: { value: '1' } })

    await found(/the code changed since this swap.*reloaded/)
    await waitFor(() => expect((screen.getByLabelText('Code version') as HTMLSelectElement).value).toBe('2'))
  })

  it('Old version: read-only, with no swap, validate, verify or approve', async () => {
    withCode()
    backend.plan = planOf(2, true)
    backend.codes.push(codeOf(2, 'css', 2))
    renderPanel()
    await enabled('Validate')
    expect(screen.queryByText(/This code was generated from plan version/)).toBeNull()
    fireEvent.change(screen.getByLabelText('Code version'), { target: { value: '1' } })

    await found(/Viewing code version 1 of 2/)
    expect(screen.getByText(/generated from plan version 1; the latest plan is version 2/)).toBeTruthy()
    await found('Static check: passed')
    expect(screen.queryByLabelText('Locator for email')).toBeNull()
    for (const name of ['Validate', 'Verify on page', 'Approve (G2)']) expect(screen.queryByRole('button', { name })).toBeNull()
  })

  it('Job fails: job_failed and a refused request show their message and leave the buttons usable', async () => {
    withCode()
    renderPanel()
    await enabled('Verify on page')
    fireEvent.click(button('Verify on page'))
    await disabled('Validate')
    await endJob('vfy_1', 'job_failed', { error: { code: 'internal_error', message: 'the job crashed', details: null } })
    await found('the job crashed (internal_error)')
    await enabled('Verify on page')
    expect(button('Validate').disabled).toBe(false)

    backend.nextError = {
      route: 'POST /codegen/code/code_1/verify',
      response: failure(403, 'gate_not_satisfied', 'origin has no G0 approval'),
    }
    fireEvent.click(button('Verify on page'))
    await found('origin has no G0 approval (gate_not_satisfied)')
    await enabled('Verify on page')
  })

  it('Several pages: members of every page, each with its result and a check of the current page', async () => {
    withCode()
    const password: Finding = {
      ...finding,
      accessible_name: 'Password',
      locators: [{ strategy: 'label', args: { text: 'Password' }, expr: 'get_by_label("Password")', match_count: 1, rank: 1, reliability: 'High' }],
    }
    const code = backend.codes[0]
    const [first] = code.content.page_objects
    code.content.page_objects = [
      { ...first, inspection_id: 'ins_1' },
      {
        class_name: 'AccountPage',
        module: 'account_page',
        url: 'http://site.test/account',
        inspection_id: 'ins_2',
        members: [
          {
            name: 'password',
            finding: { inspection_id: 'ins_2', finding_id: 'f_001' },
            strategy: 'label',
            args: { text: 'Password' },
            swapped: false,
            broken: false,
          },
        ],
      },
    ]
    const page = { mode: 'address' as const, problems: [], counts: [], checked_at: '2026-12-14T10:00:00Z' }
    backend.records.push(
      recordOf(1, 'live', {
        passed: false,
        problems: [{ rule: 'unreachable', message: 'Page 2: unreachable' }],
        pages: [
          { ...page, inspection_id: 'ins_1', url: first.url, passed: true },
          { ...page, inspection_id: 'ins_2', url: 'http://site.test/account', passed: false },
        ],
      }),
    )
    const openElsewhere = vi.fn()
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={client}>
        <FindingLinks.Provider
          value={{
            inspectionId: 'ins_1',
            findings: [finding],
            openFinding: () => {},
            others: [{ inspectionId: 'ins_2', page: 2, findings: [password] }],
            openElsewhere,
          }}
        >
          <CodePanel tpId="tp_1" plan={backend.plan} startClarify={() => false} />
        </FindingLinks.Provider>
      </QueryClientProvider>,
    )

    const pages = within(await screen.findByRole('list', { name: 'Live check per page' }))
    await waitFor(() => expect(pages.getAllByRole('listitem')[1].textContent).toContain('failed (by address)'))
    expect(pages.getAllByRole('listitem')[0].textContent).toContain('passed (by address)')

    const row = screen.getByRole('row', { name: /password/ })
    expect(within(row).getAllByRole('cell')[1].textContent).toBe('get_by_label("Password")')
    fireEvent.click(within(row).getByRole('button', { name: /\(page 2\)$/ }))
    expect(openElsewhere).toHaveBeenCalledWith('ins_2', 'f_001')

    fireEvent.click(button('Verify current page: page 2'))
    await waitFor(() =>
      expect(backend.calls.find((c) => c.path === '/codegen/code/code_1/verify')?.body).toEqual({
        version: 1,
        current_page_of: 'ins_2',
      }),
    )
  })

  it('Expand widens the panel', async () => {
    withCode()
    renderPanel()
    await enabled('Validate')
    fireEvent.click(button('Expand'))
    expect(button('Expand').getAttribute('aria-pressed')).toBe('true')
    expect(screen.getByRole('region', { name: 'Code' }).className).toContain('code-panel-expanded')
  })
})
