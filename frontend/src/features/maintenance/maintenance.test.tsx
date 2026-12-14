// Story 8.6: the Maintenance panel below the Code panel, one test per I/O matrix row plus the
// acceptance criterion, against an in-memory backend that follows the maintenance, inspection and
// codegen routes.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type {
  Finding,
  Inspection,
  LocatorCandidate,
  Member,
  RepairApplied,
  RepairMember,
  RepairVersion,
  TestCodeVersion,
  TestPlanVersion,
} from '../../api/types'
import { FakeEventSource } from '../../test/fakeEventSource'
import { fixtureInspection } from '../../test/fixtures'
import { FindingLinks } from '../assistant/findingLinks'
import { CodePanel } from '../codegen/CodePanel'

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const failure = (status: number, code: string, message: string, details: unknown = null) =>
  json(status, { error: { code, message, details } })

const OLD_URL = 'http://demo.test/login'
const NEW_URL = 'http://demo.test/v2/login'

function findingOf(id: string, name: string, locators: LocatorCandidate[] = []): Finding {
  return {
    finding_id: id,
    tag: 'input',
    type: 'text',
    role: 'textbox',
    accessible_name: name,
    visibility: 'visible',
    fingerprint: { tag: 'input' },
    locators,
  }
}

function locator(text: string, rank = 1): LocatorCandidate {
  return {
    strategy: 'label',
    args: { text },
    expr: `get_by_label("${text}")`,
    match_count: 1,
    rank,
    reliability: 'High',
  }
}

const ref = (inspection_id: string, finding_id: string) => ({ inspection_id, finding_id })
const repairLocator = (text: string) => ({ strategy: 'label' as const, args: { text }, expr: `get_by_label("${text}")` })

const OLD_FINDINGS = [
  findingOf('f_001', 'Email', [locator('Email')]),
  findingOf('f_002', 'Remember', [locator('Remember')]),
  findingOf('f_003', 'Log in', [locator('Log in')]),
  findingOf('f_004', 'Help'),
]
const NEW_FINDINGS = [
  findingOf('f_001', 'Email', [locator('Email'), { ...locator('E-mail address', 2), strategy: 'css', args: { selector: '#email' }, expr: 'locator("#email")' }]),
  findingOf('f_003', 'Sign in', [locator('Sign in')]),
  findingOf('f_005', 'Remember me', [locator('Remember me')]),
  findingOf('f_006', 'Remember this device', [locator('Remember this device')]),
  findingOf('f_007', 'Newsletter'),
]

function inspectionOf(id: string, findings: Finding[], status: Inspection['status'] = 'complete'): Inspection {
  return {
    ...fixtureInspection,
    inspection_id: id,
    session_id: 'ses_1',
    requested_url: NEW_URL,
    status,
    reason: status === 'complete' ? null : 'The address did not answer.',
    findings,
  }
}

const plan = {
  tp_id: 'tp_1',
  version: 1,
  versions: [1],
  session_id: 'ses_1',
  created_at: '2026-12-14T10:00:00Z',
  created_by: 'tester',
  derived_from: [],
  restored_from: null,
  content_sha256: 'plan_v1',
  content: { inspection_id: 'ins_1', goal: 'g', cases: [] },
  approved: true,
  unrenderable: [],
} as unknown as TestPlanVersion

const member = (name: string, finding: string, text: string, extra: Partial<Member> = {}): Member => ({
  name,
  finding: ref('ins_1', finding),
  strategy: 'label',
  args: { text },
  swapped: false,
  broken: false,
  ...extra,
})

function codeOf(version: number, members: Member[], extra: { inspectionId?: string; url?: string } = {}): TestCodeVersion {
  return {
    code_id: 'code_1',
    version,
    versions: Array.from({ length: version }, (_, i) => i + 1),
    session_id: 'ses_1',
    created_at: '2026-12-14T10:00:00Z',
    created_by: version === 1 ? 'codegen' : 'maintenance',
    derived_from: [],
    restored_from: null,
    content_sha256: `code_v${version}`,
    content: {
      tp_id: 'tp_1',
      plan_version: 1,
      inspection_id: extra.inspectionId ?? 'ins_1',
      page_objects: [{ class_name: 'LoginPage', module: 'login_page', url: extra.url ?? OLD_URL, members }],
      cases: [
        { tc_id: 'tc_1', test_name: 'test_log_in', title: 'Log in', steps: [], expected: [] },
        { tc_id: 'tc_2', test_name: 'test_remember', title: 'Remember me', steps: [], expected: [] },
      ],
    } as unknown as TestCodeVersion['content'],
    files: [{ path: 'pages/login_page.py', text: 'class LoginPage:\n    pass\n' }],
    warnings: [],
    changed: false,
    approved: version > 1,
  }
}

const CODE_V1 = codeOf(1, [
  member('email', 'f_001', 'Email'),
  member('remember', 'f_002', 'Remember'),
  member('submit', 'f_003', 'Log in'),
  member('help', 'f_004', 'Help'),
])

function repairMembers(): RepairMember[] {
  return [
    {
      name: 'email',
      page: 'LoginPage',
      status: 'unchanged',
      old_finding: ref('ins_1', 'f_001'),
      old_locator: repairLocator('Email'),
      candidates: [{ finding: ref('ins_2', 'f_001'), score: 1, differences: [], locator: locator('Email') }],
      chosen: { finding: ref('ins_2', 'f_001'), locator: repairLocator('Email') },
      affected: ['tc_1'],
      answer: null,
    },
    {
      name: 'remember',
      page: 'LoginPage',
      status: 'ambiguous',
      old_finding: ref('ins_1', 'f_002'),
      old_locator: repairLocator('Remember'),
      candidates: [
        {
          finding: ref('ins_2', 'f_005'),
          score: 0.81,
          differences: [{ field: 'accessible_name', old: 'Remember', new: 'Remember me' }],
          locator: locator('Remember me'),
        },
        {
          finding: ref('ins_2', 'f_006'),
          score: 0.79,
          differences: [{ field: 'accessible_name', old: 'Remember', new: 'Remember this device' }],
          locator: locator('Remember this device'),
        },
      ],
      chosen: null,
      affected: ['tc_2'],
      answer: null,
    },
    {
      name: 'submit',
      page: 'LoginPage',
      status: 'changed',
      old_finding: ref('ins_1', 'f_003'),
      old_locator: repairLocator('Log in'),
      candidates: [
        {
          finding: ref('ins_2', 'f_003'),
          score: 0.9,
          differences: [{ field: 'accessible_name', old: 'Log in', new: 'Sign in' }],
          locator: locator('Sign in'),
        },
      ],
      chosen: { finding: ref('ins_2', 'f_003'), locator: repairLocator('Sign in') },
      affected: ['tc_1'],
      answer: null,
    },
    {
      name: 'help',
      page: 'LoginPage',
      status: 'missing',
      old_finding: ref('ins_1', 'f_004'),
      old_locator: repairLocator('Help'),
      candidates: [],
      chosen: null,
      affected: ['tc_1'],
      answer: null,
    },
  ]
}

function repairOf(version: number, members: RepairMember[], extra: Partial<RepairVersion> = {}): RepairVersion {
  const unrepaired = members
    .filter((m) => (m.answer ? typeof m.answer.choice !== 'object' : !m.chosen))
    .map((m) => ({
      member: `${m.page}.${m.name}`,
      status: m.status,
      answer: typeof m.answer?.choice === 'string' ? m.answer.choice : null,
      affected: m.affected ?? [],
    }))
  return {
    repair_id: 'rep_1',
    version,
    versions: Array.from({ length: version }, (_, i) => i + 1),
    session_id: 'ses_1',
    created_at: `2026-12-14T11:0${version}:00Z`,
    created_by: version === 1 ? 'maintenance' : 'tester',
    derived_from: [],
    content_sha256: `rep_v${version}`,
    content: {
      code_id: 'code_1',
      code_version: 1,
      pages: [{ class_name: 'LoginPage', source_inspection_id: 'ins_1', inspection_id: 'ins_2', old_url: OLD_URL, new_url: NEW_URL }],
      members,
      new_elements: [ref('ins_2', 'f_007')],
      flags: [{ tc_id: 'tc_1', kind: 'goto', value: OLD_URL, old_url: OLD_URL, new_url: NEW_URL }],
    },
    explanations: {
      'LoginPage.submit': {
        member: 'submit',
        page: 'LoginPage',
        repair_version: 1,
        evidence_sha256: 'e1',
        status: 'explained',
        session_id: 'ses_1',
        response_id: 'resp_exp1',
        call_ids: ['call_1'],
        sections: { observed: [{ text: 'The button text changed from Log in to Sign in.', refs: [] }] },
        withheld_notice: null,
        note: null,
      },
      'LoginPage.remember': {
        member: 'remember',
        page: 'LoginPage',
        repair_version: 1,
        evidence_sha256: 'e2',
        status: 'unavailable',
        session_id: 'ses_1',
        response_id: null,
        call_ids: [],
        note: 'No explanation: the model is unavailable. The evidence above is complete without it.',
      },
    },
    unrepaired,
    applied: null,
    ...extra,
  }
}

interface Backend {
  calls: { method: string; path: string; body: unknown; headers: Record<string, string> }[]
  codes: TestCodeVersion[]
  repairs: RepairVersion[]
  inspections: Record<string, Inspection>
  /** What the next inspection job stores. */
  nextInspection: { id: string; status: Inspection['status'] }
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
  const latest = backend.codes.at(-1)!
  const repair = backend.repairs.at(-1)
  const listed = (code: TestCodeVersion) => ({ ...code, versions: backend.codes.map((c) => c.version) })

  const inspection = /^\/inspection\/(ins_\d+)$/.exec(path)?.[1]
  if (method === 'GET' && inspection) {
    const found = backend.inspections[inspection]
    return found ? ok(found) : Promise.resolve(failure(404, 'inspection_not_found', inspection))
  }

  switch (route) {
    case 'GET /codegen/code':
      return ok([listed(latest)])
    case 'GET /codegen/code/code_1':
      return ok(listed(backend.codes.find((c) => c.version === version)!))
    case 'GET /codegen/code/code_1/validation':
      return ok({ version, static: null, live: null })
    case 'PUT /codegen/code/code_1/members/email': {
      const [page] = latest.content.page_objects
      const members = (page.members ?? []).map((m) => (m.name === 'email' ? { ...m, ...body, swapped: true } : m))
      const next = codeOf(latest.version + 1, members, { inspectionId: 'ins_2', url: NEW_URL })
      backend.codes.push(next)
      return ok(listed(next))
    }
    case 'GET /maintenance/repairs':
      return ok(repair ? [repair] : [])
    case 'POST /inspection': {
      const { id, status } = backend.nextInspection
      backend.inspections[id] = inspectionOf(id, NEW_FINDINGS, status)
      return ok({ job_id: 'job_ins', inspection_id: id, session_id: 'ses_1', queue_position: 0, inspection_status: null }, 202)
    }
    case 'POST /inspection/inspect-current': {
      backend.inspections.ins_4 = inspectionOf('ins_4', NEW_FINDINGS)
      return ok({ job_id: 'job_cur', inspection_id: 'ins_4', session_id: 'ses_1', queue_position: 0, inspection_status: null }, 202)
    }
    case 'POST /maintenance/rescans': {
      const next = repairOf(1, repairMembers())
      backend.repairs.push(next)
      return ok(next, 201)
    }
    case 'POST /maintenance/repairs/rep_1/answers': {
      const members = repair!.content.members!.map((m) => {
        if (`${m.page}.${m.name}` !== body.member) return m
        const candidate = (m.candidates ?? []).find(
          (c) => typeof body.choice === 'object' && c.finding.finding_id === body.choice.finding_id,
        )
        const chosenLocator = candidate?.locator
          ? { strategy: candidate.locator.strategy, args: candidate.locator.args, expr: candidate.locator.expr }
          : null
        return { ...m, answer: { choice: body.choice, locator: chosenLocator } }
      })
      const next = repairOf(repair!.version + 1, members)
      backend.repairs.push(next)
      return ok(next, 201)
    }
    case 'POST /maintenance/repairs/rep_1/approve': {
      const applied: RepairApplied = {
        repair_id: 'rep_1',
        repair_version: body.version,
        repair_sha256: body.content_sha256,
        code: { kind: 'test_code', id: 'code_1', version: latest.version + 1 },
        code_sha256: `code_v${latest.version + 1}`,
        needs_plan_edit: [{ tc_id: 'tc_1', reason: 'broken_member', detail: 'LoginPage.help' }],
        applied_at: '2026-12-14T12:00:00Z',
      }
      backend.codes.push(
        codeOf(latest.version + 1, [
          member('email', 'f_001', 'Email', { finding: ref('ins_2', 'f_001'), repaired_from: ref('ins_1', 'f_001') }),
          member('help', 'f_004', 'Help', { broken: true }),
        ], { inspectionId: 'ins_2', url: NEW_URL }),
      )
      backend.repairs.push({ ...repair!, applied })
      return ok(applied, 201)
    }
    case 'POST /maintenance/repairs/rep_1/explain':
      return ok({ job_id: 'resp_exp2' }, 202)
  }
  return Promise.resolve(failure(404, 'not_found', route))
}

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <FindingLinks.Provider value={{ inspectionId: 'ins_1', findings: OLD_FINDINGS, openFinding: () => {} }}>
        <CodePanel tpId="tp_1" plan={plan} startClarify={() => false} />
      </FindingLinks.Provider>
    </QueryClientProvider>,
  )
}

async function endJob(jobId: string, data: unknown) {
  await waitFor(() => expect(FakeEventSource.find(jobId)).toBeTruthy())
  act(() =>
    FakeEventSource.find(jobId)!.emit({
      event: 'job_done',
      job_id: jobId,
      step: 'done',
      status: 'done',
      ts: '2026-12-14T10:05:00Z',
      data,
    }),
  )
}

const inspectionDone = (id: string, status: Inspection['status']) =>
  endJob('job_ins', { result_kind: 'inspection', result_id: id, result_version: null, response_id: null, inspection_status: status })

const maintenance = () => within(screen.getByRole('region', { name: 'Maintenance' }))
const button = (name: string | RegExp) => maintenance().getByRole('button', { name }) as HTMLButtonElement
const found = (text: string | RegExp) => waitFor(() => expect(screen.getAllByText(text).length).toBeGreaterThan(0))
const posted = (path: string) => backend.calls.filter((c) => c.method === 'POST' && c.path === path)

/** Rescan the start page at the modified address, then compare. */
async function rescanAndCompare() {
  renderPanel()
  const field = await waitFor(() => maintenance().getByLabelText('Start page address') as HTMLInputElement)
  expect(field.value).toBe(OLD_URL) // prefilled with the current address
  fireEvent.change(field, { target: { value: NEW_URL } })
  fireEvent.click(button('Rescan start page'))
  await inspectionDone('ins_2', 'complete')
  await waitFor(() => expect(button('Compare').disabled).toBe(false))
  fireEvent.click(button('Compare'))
  await waitFor(() => expect(maintenance().getByRole('region', { name: 'Ambiguous members' })).toBeTruthy())
}

beforeEach(() => {
  backend = {
    calls: [],
    codes: [CODE_V1],
    repairs: [],
    inspections: { ins_1: inspectionOf('ins_1', OLD_FINDINGS), ins_2: inspectionOf('ins_2', NEW_FINDINGS) },
    nextInspection: { id: 'ins_2', status: 'complete' },
    nextError: null,
  }
  vi.stubGlobal('fetch', vi.fn(fetchMock))
  vi.stubGlobal('EventSource', FakeEventSource)
  FakeEventSource.instances = []
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('MaintenancePanel', () => {
  it('Full demo flow: groups, a question answered, approve, the new code version shown', async () => {
    await rescanAndCompare()
    expect(posted('/inspection')[0].body).toEqual({ session_id: 'ses_1', url: NEW_URL })
    expect(posted('/maintenance/rescans')[0].body).toEqual({
      code_id: 'code_1',
      version: 1,
      pages: [{ source_inspection_id: 'ins_1', inspection_id: 'ins_2' }],
    })
    // the rescan is never opened: nothing asks for the session's current Inspection
    expect(backend.calls.some((c) => c.path.startsWith('/inspection/current'))).toBe(false)

    // grouped, missing first; new elements listed apart
    const headings = maintenance()
      .getAllByRole('heading', { level: 4 })
      .map((h) => h.textContent)
      .filter((text) => /\(\d+\)$/.test(text ?? ''))
    expect(headings.slice(0, 5)).toEqual(['Missing (1)', 'Ambiguous (1)', 'Changed (1)', 'Unchanged (1)', 'New elements (1)'])

    // changed: old and new side by side with crops, differences, score, explanation and usage badge
    const submit = within(maintenance().getByRole('listitem', { name: 'Member LoginPage.submit' }))
    expect(submit.getByAltText(/Before: Log in/).getAttribute('src')).toBe('/api/v1/inspection/ins_1/crops/f_003')
    expect(submit.getByAltText(/Now: Sign in/).getAttribute('src')).toBe('/api/v1/inspection/ins_2/crops/f_003')
    expect(submit.getByText('score 0.90')).toBeTruthy()
    expect(submit.getByRole('row', { name: /Accessible name Log in Sign in/ })).toBeTruthy()
    expect(submit.getByText('The button text changed from Log in to Sign in.')).toBeTruthy()
    expect(submit.getByText(/Usage not recorded yet|Model usage/)).toBeTruthy()
    expect(submit.getByText('Affected tests: tc_1 Log in')).toBeTruthy()

    // the question: candidates side by side, nothing preselected; approval waits for an answer
    const remember = within(maintenance().getByRole('listitem', { name: 'Member LoginPage.remember' }))
    const radios = remember.getAllByRole('radio') as HTMLInputElement[]
    expect(radios.map((r) => r.checked)).toEqual([false, false, false])
    expect(remember.getByAltText(/Candidate 1: Remember me/)).toBeTruthy()
    expect(remember.getByAltText(/Candidate 2: Remember this device/)).toBeTruthy()
    expect((remember.getByRole('button', { name: 'Save answer' }) as HTMLButtonElement).disabled).toBe(true)
    expect(button('Approve repair (G5)').disabled).toBe(true)

    fireEvent.click(remember.getByRole('radio', { name: 'Candidate 1' }))
    fireEvent.click(remember.getByRole('button', { name: 'Save answer' }))
    await found(/You chose candidate 1/)
    const answer = posted('/maintenance/repairs/rep_1/answers')[0]
    expect(answer.body).toEqual({ member: 'LoginPage.remember', choice: ref('ins_2', 'f_005') })
    expect(answer.headers['If-Match']).toBe('1')

    // what approving changes, and what stays affected
    const approve = within(maintenance().getByRole('region', { name: 'Approve repair' }))
    expect(approve.getByText(`LoginPage address: ${OLD_URL} → ${NEW_URL}`)).toBeTruthy()
    expect(approve.getByText('LoginPage.remember: get_by_label("Remember") → get_by_label("Remember me")')).toBeTruthy()
    expect(approve.getByText('LoginPage.submit: get_by_label("Log in") → get_by_label("Sign in")')).toBeTruthy()
    const affected = within(maintenance().getByRole('region', { name: 'Still affected' }))
    expect(affected.getByText('LoginPage.help').closest('li')?.textContent).toMatch(/missing.*broken.*tc_1 Log in/)
    expect(affected.getByText(/Needs a plan edit/)).toBeTruthy()

    await waitFor(() => expect(button('Approve repair (G5)').disabled).toBe(false))
    fireEvent.click(button('Approve repair (G5)'))
    await found(/applied as code version 2/)
    expect(posted('/maintenance/repairs/rep_1/approve')[0].body).toEqual({ version: 2, content_sha256: 'rep_v2' })

    // the code panel follows the new version, with its checks and Run controls
    const code = within(screen.getByRole('region', { name: 'Code' }))
    await waitFor(() => expect((code.getByLabelText('Code version') as HTMLSelectElement).value).toBe('2'))
    expect(code.getByRole('button', { name: 'Validate' })).toBeTruthy()
    expect(screen.getByRole('region', { name: 'Run' })).toBeTruthy()
    expect(within(maintenance().getByRole('region', { name: 'Applied repair' })).getByText(/tc_1 Log in uses a member/)).toBeTruthy()
    expect(maintenance().getByRole('button', { name: 'Open code version 2' })).toBeTruthy()
    // broken marks in the members table
    expect(code.getByText('broken')).toBeTruthy()
    expect(code.getByText('repaired')).toBeTruthy()
  })

  it('Two pages: the further page is rescanned from the live browser, then Compare', async () => {
    const two = codeOf(1, [member('email', 'f_001', 'Email')])
    two.content.page_objects = [
      { ...two.content.page_objects[0], inspection_id: 'ins_1' },
      { class_name: 'AccountPage', module: 'account_page', url: 'http://demo.test/account', inspection_id: 'ins_5', members: [] },
    ]
    backend.codes = [two]
    renderPanel()
    const further = await waitFor(() => button('Rescan the page in the browser now: page 2'))
    expect(further.disabled).toBe(true) // the start page comes first
    fireEvent.click(button('Rescan start page'))
    await inspectionDone('ins_2', 'complete')
    await waitFor(() => expect(further.disabled).toBe(false))
    expect(button('Compare').disabled).toBe(true)
    fireEvent.click(further)
    await endJob('job_cur', { result_kind: 'inspection', result_id: 'ins_4', inspection_status: 'complete' })
    await waitFor(() => expect(button('Compare').disabled).toBe(false))
    expect(posted('/inspection/inspect-current')[0].body).toEqual({ session_id: 'ses_1' })
    fireEvent.click(button('Compare'))
    await waitFor(() => expect(posted('/maintenance/rescans')).toHaveLength(1))
    expect(posted('/maintenance/rescans')[0].body).toMatchObject({
      pages: [
        { source_inspection_id: 'ins_1', inspection_id: 'ins_2' },
        { source_inspection_id: 'ins_5', inspection_id: 'ins_4' },
      ],
    })
  })

  it('Unreachable address: a message, and the earlier repair stays', async () => {
    backend.repairs = [repairOf(1, repairMembers())]
    backend.nextInspection = { id: 'ins_3', status: 'unreachable' }
    renderPanel()
    await waitFor(() => expect(maintenance().getByRole('region', { name: 'Ambiguous members' })).toBeTruthy())
    fireEvent.click(button('Rescan start page'))
    await inspectionDone('ins_3', 'unreachable')

    await waitFor(() =>
      expect(maintenance().getByRole('alert').textContent).toMatch(/Page 1 could not be rescanned \(unreachable\).*did not answer/),
    )
    expect(button('Compare').disabled).toBe(true)
    expect(posted('/maintenance/rescans')).toHaveLength(0)
    expect(maintenance().getByRole('region', { name: 'Ambiguous members' })).toBeTruthy()
  })

  it('Code changed since compare: approving shows the 409 and asks to compare again', async () => {
    const members = repairMembers().map((m) => (m.status === 'ambiguous' ? { ...m, answer: { choice: 'skip' as const, locator: null } } : m))
    backend.repairs = [repairOf(2, members)]
    backend.nextError = {
      route: 'POST /maintenance/repairs/rep_1/approve',
      response: failure(409, 'code_changed', 'test code code_1 has moved to version 2 since this comparison; rescan that version'),
    }
    renderPanel()
    await waitFor(() => expect(button('Approve repair (G5)').disabled).toBe(false))
    expect(maintenance().getByText(/You skipped this question/)).toBeTruthy()
    fireEvent.click(button('Approve repair (G5)'))
    await waitFor(() => expect(maintenance().getByRole('alert').textContent).toMatch(/code_changed.*Compare again/))
    expect(backend.codes).toHaveLength(1)
  })

  it('Explanation unavailable: the evidence is shown with a note', async () => {
    backend.repairs = [repairOf(1, repairMembers())]
    renderPanel()
    const remember = within(await waitFor(() => maintenance().getByRole('listitem', { name: 'Member LoginPage.remember' })))
    expect(remember.getByText(/the model is unavailable/)).toBeTruthy()
    expect(remember.getAllByText('score 0.81').length).toBe(1)
    expect(remember.getByRole('row', { name: /Accessible name Remember Remember me/ })).toBeTruthy()
    // asking again is offered, never required
    expect(button('Explain changes').disabled).toBe(false)
    fireEvent.click(button('Explain changes'))
    await waitFor(() => expect(posted('/maintenance/repairs/rep_1/explain')).toHaveLength(1))
  })

  it('Reload: the latest repair of this code is loaded again', async () => {
    const members = repairMembers().map((m) =>
      m.status === 'ambiguous' ? { ...m, answer: { choice: ref('ins_2', 'f_006'), locator: repairLocator('Remember this device') } } : m,
    )
    backend.repairs = [repairOf(2, members)]
    renderPanel()
    await found(/You chose candidate 2/)
    const remember = within(maintenance().getByRole('listitem', { name: 'Member LoginPage.remember' }))
    expect((remember.getByRole('radio', { name: 'Candidate 2' }) as HTMLInputElement).checked).toBe(true)
  })

  it('Given an applied repair, the members table shows and can swap locators of repaired members', async () => {
    backend.codes = [
      CODE_V1,
      codeOf(2, [
        member('email', 'f_001', 'Email', { finding: ref('ins_2', 'f_001'), repaired_from: ref('ins_1', 'f_001') }),
        member('help', 'f_004', 'Help', { broken: true }),
      ], { inspectionId: 'ins_2', url: NEW_URL }),
    ]
    renderPanel()
    const code = within(screen.getByRole('region', { name: 'Code' }))
    // the repaired member resolves against the code's own page (the rescan), not the plan's
    const select = (await waitFor(() => {
      const s = code.getByLabelText('Locator for email') as HTMLSelectElement
      expect(s.disabled).toBe(false)
      return s
    })) as HTMLSelectElement
    expect(within(select).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'get_by_label("Email") (1 match)',
      'locator("#email") (1 match)',
    ])
    expect((code.getByLabelText('Locator for help') as HTMLSelectElement).disabled).toBe(true)
    expect(code.getByText('broken')).toBeTruthy()

    fireEvent.change(select, { target: { value: '1' } })
    await waitFor(() => expect(backend.calls.some((c) => c.method === 'PUT')).toBe(true))
    const put = backend.calls.find((c) => c.method === 'PUT')!
    expect(put.body).toEqual({ strategy: 'css', args: { selector: '#email' } })
    expect(put.headers['If-Match']).toBe('2')
  })
})
