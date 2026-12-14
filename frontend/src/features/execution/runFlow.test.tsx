// Story 7.5: the Run panel and the plan editor, one test per I/O matrix row, rendered below the Test
// plan and Code panels against an in-memory backend that follows their routes and gates.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type {
  Finding,
  PlanProposal,
  Run,
  RunCase,
  RunFeedback,
  Session,
  TestCase,
  TestCodeVersion,
  TestPlanVersion,
} from '../../api/types'
import { OPEN_BROWSER_VIEW } from '../../shell/browserViewEvents'
import { FakeEventSource } from '../../test/fakeEventSource'
import { FindingLinks } from '../assistant/findingLinks'
import { TestPlanPanel } from '../test_design/TestPlanPanel'

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const failure = (status: number, code: string, message: string, details: unknown = null) =>
  json(status, { error: { code, message, details } })

const finding = (finding_id: string, name: string, tag = 'input'): Finding => ({
  finding_id,
  tag,
  role: tag === 'button' ? 'button' : 'textbox',
  accessible_name: name,
  visibility: 'visible',
  fingerprint: { tag },
  locators: [],
})
const findings = [finding('f_001', 'Email'), finding('f_002', 'Log in', 'button')]

const session: Session = { session_id: 'ses_1', rev: 1, goals: [], clarification: [], actionable: true }
const ref = (finding_id: string) => ({ inspection_id: 'ins_1', finding_id })

function caseOf(tc_id: string, title: string): TestCase {
  return {
    tc_id,
    title,
    purpose: '',
    preconditions: [],
    steps: [
      { action: 'fill', target: ref('f_001'), value: 'a@b.c' },
      { action: 'click', target: ref('f_002'), value: null },
    ],
    expected: [{ target: ref('f_001'), description: null, check: 'visible', attribute: null, value: null, basis: 'tester_confirmed' }],
  }
}

function planOf(version: number, approved: boolean): TestPlanVersion {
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
    content: { inspection_id: 'ins_1', goal: 'log in', cases: [caseOf('tc_1', 'Valid login'), caseOf('tc_2', 'Empty login')] },
    approved,
    unrenderable: [],
  }
}

function codeOf(version: number, planVersion = 1, approved = true): TestCodeVersion {
  return {
    code_id: 'code_1',
    version,
    versions: [version],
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
      page_objects: [{ class_name: 'LoginPage', module: 'login_page', url: 'http://site.test/login', members: [] }],
      cases: [
        { tc_id: 'tc_1', test_name: 'test_valid', title: 'Valid login', purpose: '', steps: [], expected: [] },
        { tc_id: 'tc_2', test_name: 'test_empty', title: 'Empty login', purpose: '', steps: [], expected: [] },
      ],
    },
    files: [],
    warnings: [],
    changed: false,
    approved,
  }
}

const passed = (tc_id: string): RunCase => ({
  tc_id,
  test_name: tc_id === 'tc_1' ? 'test_valid' : 'test_empty',
  status: 'passed',
  duration_ms: 1500,
  screenshot: `runs/x/screenshots/${tc_id}.png`,
  trace: `runs/x/traces/${tc_id}.zip`,
})

const failed: RunCase = {
  ...passed('tc_2'),
  status: 'failed',
  failed_at: 'check that Email is visible',
  message: 'did not hold',
  stack: 'AssertionError: line 12',
  trace: null,
  note: 'No trace could be saved.',
}

function runOf(n: number, version: number, cases: RunCase[] | null, extra: Partial<NonNullable<Run['result']>> = {}): Run {
  const run_id = `run_${n}`
  return {
    run_id,
    code_id: 'code_1',
    version,
    state: cases ? 'finished' : 'running',
    result: cases && {
      run_id,
      code_id: 'code_1',
      version,
      content_sha256: `code_v${version}`,
      status: cases.every((c) => c.status === 'passed') ? 'passed' : 'failed',
      cases,
      browser_ms: 4200,
      started_at: '2026-12-14T10:00:00Z',
      login_reused: false,
      ...extra,
    },
  }
}

interface Backend {
  calls: { method: string; path: string; body: unknown; headers: Record<string, string> }[]
  plan: TestPlanVersion
  codes: TestCodeVersion[]
  g3: number[]
  g4: Record<number, number>
  runs: Run[]
  feedback: Record<string, RunFeedback[]>
  proposals: PlanProposal[]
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
  const ok = (value: unknown, status = 200) => Promise.resolve(json(status, value))
  const latest = backend.codes.at(-1)
  const listed = (code: TestCodeVersion) => ({ ...code, versions: backend.codes.map((c) => c.version) })
  const runsOf = (v: number) => backend.runs.filter((r) => r.version === v)
  const feedbackRun = /^\/execution\/runs\/(run_\d+)\/feedback$/.exec(path)?.[1]

  if (feedbackRun) {
    const list = (backend.feedback[feedbackRun] ??= [])
    if (method === 'POST') list.push({ tc_id: body.tc_id, text: body.text, created_at: '2026-12-14T10:00:00Z' })
    return ok(method === 'POST' ? list.at(-1) : list)
  }

  switch (route) {
    case 'GET /test_design/plans':
      return ok([
        {
          tp_id: 'tp_1',
          latest_version: backend.plan.version,
          created_at: backend.plan.created_at,
          inspection_id: 'ins_1',
          case_count: 2,
          assumption_count: 0,
        },
      ])
    case 'GET /test_design/plans/tp_1':
      return ok(backend.plan)
    case 'GET /test_design/plans/tp_1/clarification':
      return ok([])
    case 'PUT /test_design/plans/tp_1':
      backend.plan = { ...planOf(backend.plan.version + 1, false), content: { ...backend.plan.content, cases: body.cases } }
      return ok({ ...backend.plan, changed: true })
    case 'POST /test_design/plans/tp_1/approve':
      backend.plan = { ...backend.plan, approved: true }
      return ok({ gate: 'G1', session_id: 'ses_1', target: { kind: 'test_plan', id: 'tp_1', version: body.version } })
    case 'GET /test_design/plans/tp_1/proposals':
      return ok(backend.proposals)
    case 'POST /test_design/plans/tp_1/revise':
      return ok({ job_id: 'resp_rev1' }, 202)
    case 'POST /test_design/plans/tp_1/proposals/resp_rev1/accept': {
      const [proposal] = backend.proposals
      const cases = backend.plan.content.cases.map((c) => (c.tc_id === proposal.tc_id ? proposal.case : c))
      backend.plan = { ...planOf(backend.plan.version + 1, false), content: { ...backend.plan.content, cases } }
      backend.proposals = []
      return ok({ ...backend.plan, changed: true })
    }
    case 'POST /test_design/plans/tp_1/proposals/resp_rev1/discard': {
      const [proposal] = backend.proposals
      backend.proposals = []
      return ok(proposal)
    }
    case 'GET /usage/ses_1':
      return ok({
        session_id: 'ses_1',
        responses: [{ response_id: 'resp_rev1', model: 'qwen-test', call_ids: [], calls: 1, total_tokens: 900, response_ms: 2000 }],
        records: [],
        total_calls: 1,
        total_tokens: 900,
        total_response_ms: 2000,
      })
    case 'GET /codegen/code':
      return ok(latest ? [listed(latest)] : [])
    case 'GET /codegen/code/code_1':
      return ok(listed(backend.codes.find((c) => c.version === version)!))
    case 'GET /codegen/code/code_1/validation': {
      const record = (kind: string) => ({ kind, passed: true, problems: [], content_sha256: `code_v${version}` })
      return ok({ version, static: record('static'), live: record('live') })
    }
    case 'POST /codegen/code': {
      const created = codeOf((latest?.version ?? 0) + 1, body.version, false)
      backend.codes.push(created)
      return ok({ ...listed(created), changed: true }, 201)
    }
    case 'POST /codegen/code/code_1/approve':
      latest!.approved = true
      return ok({ gate: 'G2' })
    case 'GET /execution/approvals':
      return ok({ approved: backend.g3.includes(version), rerun_approved: (backend.g4[version] ?? 0) >= 1 && (backend.g4[version] ?? 0) >= runsOf(version).length })
    case 'POST /execution/approve':
      backend.g3.push(body.version)
      return ok({ gate: 'G3' })
    case 'POST /execution/approve-rerun':
      backend.g4[body.version] = (backend.g4[body.version] ?? 0) + 1
      return ok({ gate: 'G4' })
    case 'GET /execution/runs':
      return ok(runsOf(version))
    case 'POST /execution/runs': {
      const run = runOf(backend.runs.length + 1, body.version, null, {})
      backend.runs.push(run)
      return ok({ run_id: run.run_id, job_id: run.run_id, queue_position: 0 }, 202)
    }
  }
  return Promise.resolve(failure(404, 'not_found', route))
}

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <FindingLinks.Provider value={{ inspectionId: 'ins_1', findings, openFinding: () => {} }}>
        <TestPlanPanel session={session} inspectionId="ins_1" scopeCount={2} />
      </FindingLinks.Provider>
    </QueryClientProvider>,
  )
}

async function emit(jobId: string, event: string, data: unknown, step = 'done') {
  await waitFor(() => expect(FakeEventSource.find(jobId)).toBeTruthy())
  act(() =>
    FakeEventSource.find(jobId)!.emit({ event, job_id: jobId, step, status: 'done', ts: '2026-12-14T10:05:00Z', data }),
  )
}

/** The Runner stores the result of the running run, then the job ends. */
async function finishRun(n: number, cases: RunCase[]) {
  await waitFor(() => expect(FakeEventSource.find(`run_${n}`)).toBeTruthy())
  const at = backend.runs.findIndex((r) => r.run_id === `run_${n}`)
  backend.runs[at] = runOf(n, backend.runs[at].version, cases)
  await emit(`run_${n}`, 'job_done', { result_kind: 'run', result_id: `run_${n}` })
}

const button = (name: string) => screen.getByRole('button', { name }) as HTMLButtonElement
const enabled = (name: string) => waitFor(() => expect(button(name).disabled, name).toBe(false))
const disabled = (name: string) => waitFor(() => expect(button(name).disabled).toBe(true))
const found = (text: string | RegExp) => waitFor(() => expect(screen.getByText(text)).toBeTruthy())
const runPanel = () => within(screen.getByRole('region', { name: 'Run' }))
const posted = (path: string) => backend.calls.filter((c) => c.method === 'POST' && c.path === path).map((c) => c.body)
const result = (name: string) => within(screen.getByRole('listitem', { name: `Result of ${name}` }))

/** An approved plan and code version 1 with both checks and G2. */
function ready() {
  backend.plan = planOf(1, true)
  backend.codes = [codeOf(1)]
}

/** ready(), plus one finished run in which the second test failed. */
function ran() {
  ready()
  backend.g3 = [1]
  backend.runs = [runOf(1, 1, [passed('tc_1'), failed])]
}

function proposalOf(): PlanProposal {
  const previous = caseOf('tc_2', 'Empty login')
  const next = {
    ...previous,
    steps: [{ ...previous.steps[0], value: '' }, previous.steps[1]],
    expected: [...previous.expected, { ...previous.expected[0], target: ref('f_002'), basis: 'assumption' as const }],
  }
  return {
    tp_id: 'tp_1',
    tc_id: 'tc_2',
    run_id: 'run_1',
    response_id: 'resp_rev1',
    created_at: '2026-12-14T10:10:00Z',
    base_version: 1,
    run_plan_version: 1,
    plan_moved: false,
    previous,
    case: next,
    changes: [
      { section: 'steps', status: 'changed', index: 0, previous_index: 0 },
      { section: 'expected', status: 'added', index: 1 },
    ],
  }
}

beforeEach(() => {
  backend = { calls: [], plan: planOf(1, false), codes: [], g3: [], g4: {}, runs: [], feedback: {}, proposals: [], nextError: null }
  vi.stubGlobal('fetch', vi.fn(fetchMock))
  vi.stubGlobal('EventSource', FakeEventSource)
  FakeEventSource.instances = []
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('RunPanel', () => {
  it('First run: G3, run with progress and the browser view, results', async () => {
    ready()
    const opened = vi.fn()
    window.addEventListener(OPEN_BROWSER_VIEW, opened)
    renderPanel()
    await enabled('Approve to run (G3)')
    expect(button('Run tests').disabled).toBe(true)
    expect(screen.queryByRole('button', { name: 'Approve rerun (G4)' })).toBeNull()
    expect(screen.queryByRole('group', { name: 'Tests to rerun' })).toBeNull()
    expect((screen.getByLabelText('Reuse my login') as HTMLInputElement).checked).toBe(false)

    fireEvent.click(button('Approve to run (G3)'))
    await enabled('Run tests')
    expect(button('Approve to run (G3)').disabled).toBe(true)
    expect(posted('/execution/approve')).toEqual([{ code_id: 'code_1', version: 1, content_sha256: 'code_v1' }])

    fireEvent.click(button('Run tests'))
    await emit('run_1', 'job_progress', { message: 'Running test 1 of 2: test_valid', done: 0, total: 2 }, 'test')
    await found('Running test 1 of 2: test_valid')
    expect(opened).toHaveBeenCalledOnce()
    expect(button('Run tests').disabled).toBe(true)
    expect(posted('/execution/runs')).toEqual([{ code_id: 'code_1', version: 1, reuse_login: false, tc_ids: null }])

    await finishRun(1, [passed('tc_1'), passed('tc_2')])
    await found(/1 of 1|2 of 2 passed/)
    expect(result('Valid login').getByText('1.5 s')).toBeTruthy()
    expect(result('Valid login').getByRole('link', { name: 'Download trace' }).getAttribute('href')).toBe(
      '/api/v1/execution/runs/run_1/cases/tc_1/trace',
    )
    expect(runPanel().getByText(/Browser time: 4\.2 s/)).toBeTruthy()
    window.removeEventListener(OPEN_BROWSER_VIEW, opened)
  })

  it('Reload: an approved version stays approved, and a running run is reattached', async () => {
    ready()
    backend.g3 = [1]
    renderPanel()
    await enabled('Run tests')
    expect(button('Approve to run (G3)').disabled).toBe(true)
    cleanup()

    backend.runs = [runOf(1, 1, null)]
    renderPanel()
    await found('Running…')
    expect(button('Run tests').disabled).toBe(true)
    await finishRun(1, [passed('tc_1'), passed('tc_2')])
    await found(/2 of 2 passed/)
    await enabled('Approve rerun (G4)')
  })

  it('Rerun: G4, then only the chosen tests, listed newest first', async () => {
    ran()
    renderPanel()
    await enabled('Approve rerun (G4)')
    expect(button('Run tests').disabled).toBe(true)
    fireEvent.click(button('Approve rerun (G4)'))
    await enabled('Run tests')
    expect(button('Approve rerun (G4)').disabled).toBe(true)

    fireEvent.click(screen.getByRole('checkbox', { name: 'Valid login' }))
    fireEvent.click(screen.getByRole('checkbox', { name: 'Empty login' }))
    expect(button('Run tests').disabled).toBe(true) // nothing chosen
    fireEvent.click(screen.getByRole('checkbox', { name: 'Empty login' }))
    fireEvent.click(button('Run tests'))
    await finishRun(2, [passed('tc_2')])
    await found(/Run 2, code version 1: 1 of 1 passed/)
    expect(posted('/execution/runs')).toEqual([{ code_id: 'code_1', version: 1, reuse_login: false, tc_ids: ['tc_2'] }])
    const heads = screen.getAllByRole('button', { name: /Run \d, code version/ })
    expect(heads.map((h) => h.textContent)).toEqual([
      expect.stringContaining('Run 2'),
      expect.stringContaining('Run 1'),
    ])
  })

  it('Failed test: failing step, message, collapsed stack, screenshot, and why there is no trace', async () => {
    ran()
    renderPanel()
    await found('Failed step: check that Email is visible')
    const failedCase = result('Empty login')
    expect(failedCase.getByText('did not hold')).toBeTruthy()
    const stack = failedCase.getByText('AssertionError: line 12').closest('details')!
    expect(stack.open).toBe(false)
    expect(failedCase.getByRole('img').getAttribute('src')).toBe('/api/v1/execution/runs/run_1/cases/tc_2/screenshot')
    expect(failedCase.queryByRole('link', { name: 'Download trace' })).toBeNull()
    expect(failedCase.getByText('No trace: none was saved.')).toBeTruthy()
    expect(failedCase.getByText('No trace could be saved.')).toBeTruthy()
  })

  it('Feedback to rerun: accept the marked proposal, then G1, code, G2, G3 and run again', async () => {
    ran()
    renderPanel()
    await found('Failed step: check that Email is visible')
    const card = () => result('Empty login')
    expect((card().getByRole('button', { name: 'Propose a revision' }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Feedback on Empty login'), { target: { value: 'Leave the email empty' } })
    fireEvent.click(card().getByRole('button', { name: 'Propose a revision' }))

    await waitFor(() => expect(posted('/test_design/plans/tp_1/revise')).toEqual([{ run_id: 'run_1', tc_id: 'tc_2' }]))
    expect(posted('/execution/runs/run_1/feedback')).toEqual([{ tc_id: 'tc_2', text: 'Leave the email empty' }])
    backend.proposals = [proposalOf()]
    await emit('resp_rev1', 'job_done', { result_kind: 'proposal', result_id: 'resp_rev1', response_id: 'resp_rev1' })

    const proposed = await screen.findByRole('group', { name: 'Proposed' })
    expect(within(proposed).getByText('changed')).toBeTruthy()
    expect(within(proposed).getByText('added')).toBeTruthy()
    expect(within(screen.getByRole('group', { name: 'Current' })).getByText('changed')).toBeTruthy()
    await found(/qwen-test · 1 call/)

    fireEvent.click(button('Accept'))
    await found(/Revision saved as plan version 2\. The plan needs approval again \(G1\):/)
    expect(backend.calls.find((c) => c.path.endsWith('/accept'))!.headers['If-Match']).toBe('1')
    expect(screen.queryByRole('group', { name: 'Proposed' })).toBeNull()

    // the added check is an assumption until the tester confirms it
    expect(button('Approve (G1)').disabled).toBe(true)
    fireEvent.click(button('Edit'))
    const unconfirmed = screen.getAllByLabelText('Tester confirmed').filter((box) => !(box as HTMLInputElement).checked)
    expect(unconfirmed).toHaveLength(1)
    fireEvent.click(unconfirmed[0])
    fireEvent.click(button('Save'))
    await enabled('Approve (G1)')
    fireEvent.click(button('Approve (G1)'))
    await enabled('Generate code')
    fireEvent.click(button('Generate code'))
    await enabled('Approve (G2)')
    fireEvent.click(button('Approve (G2)'))
    await enabled('Approve to run (G3)')
    fireEvent.click(button('Approve to run (G3)'))
    await enabled('Run tests') // the new version has not run, so it needs no G4
    fireEvent.click(button('Run tests'))
    await finishRun(2, [passed('tc_1'), passed('tc_2')])
    await found(/Run 2, code version 2: 2 of 2 passed/)
    expect(screen.getByRole('button', { name: /Run 1, code version 1: 1 of 2 passed/ })).toBeTruthy()
  })

  it('Proposal: Discard drops it; Edit accepts it and opens the plan editor', async () => {
    ran()
    backend.proposals = [proposalOf()]
    renderPanel()
    fireEvent.click(await screen.findByRole('button', { name: 'Discard' }))
    await waitFor(() => expect(screen.queryByRole('group', { name: 'Proposed' })).toBeNull())
    expect(backend.plan.version).toBe(1)
    cleanup()

    backend.proposals = [proposalOf()]
    renderPanel()
    await screen.findByRole('group', { name: 'Proposed' })
    fireEvent.click(screen.getAllByRole('button', { name: 'Edit' }).at(-1)!)
    await found(/Revision saved as plan version 2/)
    expect((screen.getByLabelText('Value of step 1 of case 2') as HTMLInputElement).value).toBe('')
    expect(screen.getByLabelText('Element of expected result 2 of case 2')).toBeTruthy()
  })

  it.each([
    [403, 'gate_not_satisfied', 'origin has no G0 approval'],
    [409, 'run_in_progress', 'tests are running in the Runner'],
    [503, 'runner_unavailable', 'the Runner could not take the run'],
  ])('Refused (%i): the message is shown and the buttons stay usable', async (status, code, message) => {
    ready()
    backend.g3 = [1]
    backend.nextError = { route: 'POST /execution/runs', response: failure(status, code, message) }
    renderPanel()
    await enabled('Run tests')
    fireEvent.click(button('Run tests'))
    await found(`${message} (${code})`)
    await enabled('Run tests')
  })

  it('Older code version: it needs G2, and with it can be approved and run', async () => {
    ready()
    backend.plan = planOf(2, true)
    backend.codes = [codeOf(1, 1, false), codeOf(2, 2)]
    renderPanel()
    await enabled('Approve to run (G3)')
    fireEvent.change(screen.getByLabelText('Code version'), { target: { value: '1' } })
    await found('Approve the code (G2) before approving it to run.')
    expect(button('Approve to run (G3)').disabled).toBe(true)

    backend.codes[0].approved = true
    cleanup()
    renderPanel()
    await enabled('Approve to run (G3)')
    fireEvent.change(screen.getByLabelText('Code version'), { target: { value: '1' } })
    await found('Approve code version 1 to run it.')
    await enabled('Approve to run (G3)')
    fireEvent.click(button('Approve to run (G3)'))
    await enabled('Run tests')
    fireEvent.click(button('Run tests'))
    await finishRun(1, [passed('tc_1'), passed('tc_2')])
    await found(/Run 1, code version 1: 2 of 2 passed/)
    expect(posted('/execution/runs')).toMatchObject([{ version: 1 }])
  })
})

describe('Plan editor', () => {
  const change = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } })
  const click = (name: string) => fireEvent.click(button(name))
  const sent = () => (backend.calls.find((c) => c.method === 'PUT')!.body as { cases: TestCase[] }).cases[0]

  async function edit() {
    backend.plan = planOf(1, true)
    renderPanel()
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }))
  }

  it('Edit steps: add, remove, reorder and change them and the checks; saving makes a version that needs G1', async () => {
    await edit()
    click('Move step 2 of case 1 up')
    click('Add step to case 1')
    change('Action of step 3 of case 1', 'press')
    change('Element of step 3 of case 1', 'ins_1/f_002')
    change('Value of step 3 of case 1', 'Enter')
    click('Remove step 1 of case 1')

    click('Add precondition to case 1')
    change('Element of precondition 1 of case 1', 'ins_1/f_002')
    click('Add expected result to case 1')
    change('Check kind of expected result 2 of case 1', 'url_contains')
    change('Value of expected result 2 of case 1', '/home')
    click('Remove expected result 1 of case 1')
    click('Save')

    await found(/Approve version 2 of the test plan \(G1\)/)
    expect(sent().steps).toEqual([
      { action: 'fill', target: ref('f_001'), value: 'a@b.c' },
      { action: 'press', target: ref('f_002'), value: 'Enter' },
    ])
    expect(sent().preconditions).toEqual([
      { target: ref('f_002'), description: null, check: 'visible', attribute: null, value: null, basis: 'assumption' },
    ])
    expect(sent().expected).toEqual([
      { target: null, description: null, check: 'url_contains', attribute: null, value: '/home', basis: 'assumption' },
    ])
  })

  it('Edit steps refused: a 422 lists each problem and keeps the draft', async () => {
    await edit()
    change('Action of step 2 of case 1', 'goto')
    expect(screen.queryByLabelText('Element of step 2 of case 1')).toBeNull()
    backend.nextError = {
      route: 'PUT /test_design/plans/tp_1',
      response: failure(422, 'invalid_plan', 'the edited plan is invalid', {
        problems: [
          { tc_id: 'tc_1', path: 'steps[1]', message: 'goto needs a value' },
          { tc_id: 'tc_1', path: 'expected[0]', message: 'value_equals needs a text field' },
        ],
      }),
    }
    click('Save')
    await found(/invalid_plan/)
    const alert = screen.getByRole('alert').textContent
    expect(alert).toContain('tc_1 steps[1]: goto needs a value')
    expect(alert).toContain('tc_1 expected[0]: value_equals needs a text field')
    expect(screen.getByLabelText('Action of step 2 of case 1')).toBeTruthy()
    await disabled('Approve (G1)')
  })
})
