import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Finding, Session, TestPlanContent } from '../../api/types'
import { FakeEventSource } from '../../test/fakeEventSource'
import { FindingLinks } from '../assistant/findingLinks'
import { TestPlanPanel } from './TestPlanPanel'

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const finding: Finding = {
  finding_id: 'f_001',
  tag: 'input',
  type: 'email',
  role: 'textbox',
  accessible_name: 'Email',
  visibility: 'visible',
  fingerprint: { tag: 'input' },
  locators: [],
}

const session: Session = {
  session_id: 'ses_1',
  rev: 1,
  goals: [{ text: 'test the login form', set_at: '2026-11-20T10:00:00Z' }],
  scope: { inspection_id: 'ins_1', refs: [{ inspection_id: 'ins_1', finding_id: 'f_001' }] },
  clarification: [],
  actionable: true,
}

function contentOf(preconditionBasis: 'assumption' | 'tester_confirmed', expectedBasis: 'assumption' | 'tester_confirmed'): TestPlanContent {
  return {
    inspection_id: 'ins_1',
    goal: 'test the login form',
    cases: [
      {
        tc_id: 'tc_1',
        title: 'Submit with a valid email',
        purpose: 'Checks the login form accepts a valid email',
        preconditions: [
          {
            target: { inspection_id: 'ins_1', finding_id: 'f_001' },
            description: 'the email field is empty',
            check: 'value_equals',
            attribute: null,
            value: '',
            basis: preconditionBasis,
          },
        ],
        steps: [
          { action: 'fill', target: { inspection_id: 'ins_1', finding_id: 'f_001' }, value: 'tester@example.com' },
        ],
        expected: [
          {
            target: { inspection_id: 'ins_1', finding_id: 'f_001' },
            description: 'the email field shows the typed value',
            check: 'value_equals',
            attribute: null,
            value: 'tester@example.com',
            basis: expectedBasis,
          },
        ],
      },
    ],
  }
}

function versionEnvelope(version: number, versions: number[], content: TestPlanContent) {
  return {
    tp_id: 'tp_1',
    version,
    versions,
    session_id: 'ses_1',
    created_at: '2026-12-13T10:00:00Z',
    created_by: version === 1 ? 'assistant' : 'tester',
    derived_from: [],
    restored_from: null,
    content_sha256: `hash_v${version}`,
    content,
    approved: false,
    unrenderable: [],
  }
}

interface Backend {
  calls: { method: string; url: string; body: unknown; headers: Record<string, string> }[]
  versions: Map<number, ReturnType<typeof versionEnvelope>>
  latest: number
  turns: { clr_id: string; tc_id: string; path: string; target: unknown; question: string; answer: string | null; skipped: boolean }[]
  approved: { version: number; content_sha256: string; approved_at: string } | null
  nextConflict: boolean
  nextInvalid: boolean
}

function makeBackend(): Backend {
  return {
    calls: [],
    versions: new Map([[1, versionEnvelope(1, [1], contentOf('assumption', 'assumption'))]]),
    latest: 1,
    turns: [],
    approved: null,
    nextConflict: false,
    nextInvalid: false,
  }
}

let backend: Backend

function fetchMock(input: string, init?: RequestInit) {
  const method = init?.method ?? 'GET'
  const headers = (init?.headers as Record<string, string>) ?? {}
  const body = init?.body ? JSON.parse(init.body as string) : undefined
  const [path, query] = input.split('?')
  backend.calls.push({ method, url: path, body, headers })
  const params = new URLSearchParams(query ?? '')

  if (method === 'POST' && path === '/api/v1/test_design/plans') {
    return Promise.resolve(json(202, { job_id: 'resp_gen1', confidence: 0.9 }))
  }
  if (method === 'GET' && path === '/api/v1/test_design/plans') {
    const summaries = [...backend.versions.entries()]
      .filter(([v]) => v === backend.latest)
      .map(([, env]) => ({
        tp_id: env.tp_id,
        latest_version: env.version,
        created_at: env.created_at,
        inspection_id: env.content.inspection_id,
        goal: env.content.goal,
        case_count: env.content.cases.length,
        assumption_count: assumptionsOf(env.content),
      }))
    return Promise.resolve(json(200, summaries))
  }
  if (method === 'GET' && path === '/api/v1/test_design/plans/tp_1') {
    const version = params.get('version') ? Number(params.get('version')) : backend.latest
    const env = backend.versions.get(version)
    if (!env) return Promise.resolve(json(404, { error: { code: 'version_not_found', message: 'no such version', details: null } }))
    return Promise.resolve(
      json(200, {
        ...env,
        versions: [...backend.versions.keys()].sort((a, b) => a - b),
        approved: backend.approved?.version === version,
      }),
    )
  }
  if (method === 'PUT' && path === '/api/v1/test_design/plans/tp_1') {
    if (backend.nextConflict) {
      backend.nextConflict = false
      return Promise.resolve(
        json(409, { error: { code: 'version_conflict', message: 'stale version', details: { latest_version: backend.latest } } }),
      )
    }
    if (backend.nextInvalid) {
      backend.nextInvalid = false
      return Promise.resolve(
        json(422, {
          error: {
            code: 'invalid_plan',
            message: 'the edited plan is invalid',
            details: {
              problems: [
                { tc_id: 'tc_1', path: 'preconditions[0]', message: "text_contains can't read a field's value" },
                { tc_id: 'tc_1', path: 'preconditions[0]', message: 'precondition checks the value steps[0] enters' },
              ],
            },
          },
        }),
      )
    }
    const expected = Number((headers['If-Match'] ?? '').replace(/"/g, ''))
    if (expected !== backend.latest) {
      return Promise.resolve(
        json(409, { error: { code: 'version_conflict', message: 'stale version', details: { latest_version: backend.latest } } }),
      )
    }
    const nextVersion = backend.latest + 1
    const content: TestPlanContent = {
      inspection_id: 'ins_1',
      goal: 'test the login form',
      cases: body.cases.map((c: { tc_id: string; title: string; purpose: string; preconditions: unknown; steps: unknown; expected: unknown }) => c),
    }
    const env = versionEnvelope(nextVersion, [], content)
    backend.versions.set(nextVersion, env)
    backend.latest = nextVersion
    return Promise.resolve(json(200, { ...env, versions: [...backend.versions.keys()].sort((a, b) => a - b), changed: true }))
  }
  if (method === 'POST' && path === '/api/v1/test_design/plans/tp_1/clarify') {
    return Promise.resolve(json(202, { job_id: 'resp_clr1' }))
  }
  if (method === 'POST' && path === '/api/v1/test_design/plans/tp_1/clarification') {
    const turn = {
      clr_id: 'clr_1',
      tc_id: 'tc_1',
      path: 'expected[0]',
      target: { inspection_id: 'ins_1', finding_id: 'f_001' },
      question: 'What should the email field show after a valid submission?',
      answer: null,
      skipped: false,
    }
    backend.turns.push(turn)
    return Promise.resolve(json(200, turn))
  }
  if (method === 'GET' && path === '/api/v1/test_design/plans/tp_1/clarification') {
    return Promise.resolve(json(200, backend.turns))
  }
  if (method === 'POST' && path === '/api/v1/test_design/plans/tp_1/clarification/clr_1/answer') {
    const turn = backend.turns.find((t) => t.clr_id === 'clr_1')!
    turn.answer = body.text
    const current = backend.versions.get(backend.latest)!
    const preconditionBasis = (current.content.cases[0].preconditions ?? [])[0]?.basis
    const content = contentOf(preconditionBasis === 'tester_confirmed' ? 'tester_confirmed' : 'assumption', 'tester_confirmed')
    const nextVersion = backend.latest + 1
    const env = versionEnvelope(nextVersion, [], content)
    backend.versions.set(nextVersion, env)
    backend.latest = nextVersion
    return Promise.resolve(json(200, { ...env, versions: [...backend.versions.keys()].sort((a, b) => a - b), changed: true }))
  }
  if (method === 'POST' && path === '/api/v1/test_design/plans/tp_1/approve') {
    const env = backend.versions.get(backend.latest)!
    if (body.version !== env.version || body.content_sha256 !== env.content_sha256) {
      return Promise.resolve(json(409, { error: { code: 'version_conflict', message: 'stale version', details: null } }))
    }
    const approval = { version: env.version, content_sha256: env.content_sha256, approved_at: '2026-12-13T11:00:00Z' }
    backend.approved = approval
    return Promise.resolve(
      json(200, {
        gate: 'G1',
        session_id: 'ses_1',
        target: { kind: 'test_plan', id: 'tp_1', version: approval.version },
        content_sha256: approval.content_sha256,
        approved_at: approval.approved_at,
      }),
    )
  }
  if (method === 'GET' && path === '/api/v1/codegen/code') return Promise.resolve(json(200, []))
  return Promise.resolve(json(404, { error: { code: 'not_found', message: `${method} ${path}`, details: null } }))
}

const isDisabled = (el: HTMLElement) => (el as HTMLButtonElement).disabled

function assumptionsOf(content: TestPlanContent): number {
  let n = 0
  for (const tc of content.cases) for (const item of [...(tc.preconditions ?? []), ...tc.expected]) if (item.basis === 'assumption') n += 1
  return n
}

function renderPanel(scopeCount = 1) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <FindingLinks.Provider value={{ inspectionId: 'ins_1', findings: [finding], openFinding: () => {} }}>
        <TestPlanPanel session={session} inspectionId="ins_1" scopeCount={scopeCount} />
      </FindingLinks.Provider>
    </QueryClientProvider>,
  )
}

async function finishJob(jobId: string, data: Record<string, unknown>) {
  await waitFor(() => expect(FakeEventSource.find(jobId)).toBeTruthy())
  act(() =>
    FakeEventSource.find(jobId)!.emit({
      event: 'job_done',
      job_id: jobId,
      step: 'done',
      status: 'done',
      ts: '2026-12-13T10:05:00Z',
      data,
    }),
  )
}

beforeEach(() => {
  backend = makeBackend()
  vi.stubGlobal('fetch', vi.fn(fetchMock))
  vi.stubGlobal('EventSource', FakeEventSource)
  FakeEventSource.instances = []
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('TestPlanPanel', () => {
  it('No plan yet: disabled with an empty Scope; generating with a non-empty Scope renders v1 with an assumption badge and a disabled Approve', async () => {
    renderPanel(0)
    expect(isDisabled(screen.getByRole('button', { name: 'Generate test plan' }))).toBe(true)
    cleanup()

    renderPanel(1)
    const generate = screen.getByRole('button', { name: 'Generate test plan' })
    expect(isDisabled(generate)).toBe(false)
    fireEvent.click(generate)

    await finishJob('resp_gen1', { result_kind: 'test_plan', result_id: 'tp_1', result_version: 1, response_id: 'resp_gen1' })

    await waitFor(() => expect(screen.getByText('Submit with a valid email')).toBeTruthy())
    expect(screen.getAllByText('assumption').length).toBeGreaterThan(0)
    expect(isDisabled(screen.getByRole('button', { name: 'Approve (G1)' }))).toBe(true)
    expect(isDisabled(screen.getByRole('button', { name: 'Clarify next assumption' }))).toBe(false)
    // FindingLink renders as a button for the resolved Finding ref (Story 5.5's FR-16 reuse).
    expect(screen.getAllByRole('button', { name: /Open finding 1/ }).length).toBeGreaterThan(0)
  })

  it('Clarify asks about the next open assumption; answering resolves it into a new version', async () => {
    renderPanel()
    fireEvent.click(screen.getByRole('button', { name: 'Generate test plan' }))
    await finishJob('resp_gen1', { result_kind: 'test_plan', result_id: 'tp_1', result_version: 1, response_id: 'resp_gen1' })
    await waitFor(() => expect(isDisabled(screen.getByRole('button', { name: 'Clarify next assumption' }))).toBe(false))

    fireEvent.click(screen.getByRole('button', { name: 'Clarify next assumption' }))
    await finishJob('resp_clr1', { result_kind: 'clarification', result_id: 'resp_clr1', response_id: 'resp_clr1' })

    await waitFor(() => expect(screen.getByLabelText('Your answer')).toBeTruthy())
    expect(screen.getByText(/What should the email field show/)).toBeTruthy()

    fireEvent.change(screen.getByLabelText('Your answer'), { target: { value: 'tester@example.com' } })
    fireEvent.click(screen.getByRole('button', { name: 'Answer' }))

    await waitFor(() => expect(backend.latest).toBe(2))
    await waitFor(() => expect(screen.getAllByText('tester confirmed').length).toBeGreaterThan(0))
    // One assumption (the precondition) still open: Approve stays disabled, Clarify stays enabled.
    expect(isDisabled(screen.getByRole('button', { name: 'Approve (G1)' }))).toBe(true)
  })

  it('Editing to resolve the last assumption enables Approve; approving shows the recorded G1; an older version is read-only', async () => {
    renderPanel()
    fireEvent.click(screen.getByRole('button', { name: 'Generate test plan' }))
    await finishJob('resp_gen1', { result_kind: 'test_plan', result_id: 'tp_1', result_version: 1, response_id: 'resp_gen1' })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Edit' })).toBeTruthy())

    fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
    const confirmBoxes = screen.getAllByLabelText('Tester confirmed')
    expect(confirmBoxes).toHaveLength(2) // precondition + expected, both still basis `assumption`
    fireEvent.click(confirmBoxes[0])
    fireEvent.click(confirmBoxes[1])
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(backend.latest).toBe(2))
    await waitFor(() => expect(isDisabled(screen.getByRole('button', { name: 'Approve (G1)' }))).toBe(false))
    expect(screen.queryByText('assumption')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'Approve (G1)' }))
    await waitFor(() => expect(screen.getByText(/Approved \(G1\)/)).toBeTruthy())

    // A version picker now exists (v1 and v2); switching to v1 hides edit/clarify/approve and shows v1's content.
    const picker = screen.getByLabelText('Version')
    fireEvent.change(picker, { target: { value: '1' } })
    await waitFor(() => expect(screen.getAllByText('assumption').length).toBeGreaterThan(0))
    expect(screen.queryByRole('button', { name: 'Edit' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Clarify next assumption' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Approve (G1)' })).toBeNull()
    expect(screen.getByText(/Viewing version 1 of 2/)).toBeTruthy()
  })

  it('on 409 version_conflict, editing shows the conflict message and reloads the latest version', async () => {
    renderPanel()
    fireEvent.click(screen.getByRole('button', { name: 'Generate test plan' }))
    await finishJob('resp_gen1', { result_kind: 'test_plan', result_id: 'tp_1', result_version: 1, response_id: 'resp_gen1' })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Edit' })).toBeTruthy())

    backend.nextConflict = true
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(screen.getByText(/updated elsewhere/)).toBeTruthy())
  })

  it('Story 5.6: each check is shown in plain words on the card and under the open question', async () => {
    renderPanel()
    fireEvent.click(screen.getByRole('button', { name: 'Generate test plan' }))
    await finishJob('resp_gen1', { result_kind: 'test_plan', result_id: 'tp_1', result_version: 1, response_id: 'resp_gen1' })
    await waitFor(() => expect(screen.getByText(/Check: Email has the value “”/)).toBeTruthy())
    expect(screen.getByText(/Check: Email has the value “tester@example.com”/)).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Clarify next assumption' }))
    await finishJob('resp_clr1', { result_kind: 'clarification', result_id: 'resp_clr1', response_id: 'resp_clr1' })
    await waitFor(() => expect(screen.getByLabelText('Your answer')).toBeTruthy())
    expect(screen.getByText('Check that will run: Email has the value “tester@example.com”')).toBeTruthy()
  })

  it('Story 5.6: changing a check kind unticks "Tester confirmed" and the PUT carries the new check', async () => {
    renderPanel()
    fireEvent.click(screen.getByRole('button', { name: 'Generate test plan' }))
    await finishJob('resp_gen1', { result_kind: 'test_plan', result_id: 'tp_1', result_version: 1, response_id: 'resp_gen1' })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Edit' })).toBeTruthy())

    fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
    const confirm = () => screen.getAllByLabelText('Tester confirmed')[0] as HTMLInputElement
    fireEvent.click(confirm())
    expect(confirm().checked).toBe(true)
    expect(screen.getByLabelText('Value of precondition 1 of case 1')).toBeTruthy()

    fireEvent.change(screen.getByLabelText('Check kind of precondition 1 of case 1'), { target: { value: 'visible' } })
    expect(confirm().checked).toBe(false)
    expect(screen.queryByLabelText('Value of precondition 1 of case 1')).toBeNull()
    expect(screen.getByText(/Check: Email is visible/)).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(backend.latest).toBe(2))
    const put = backend.calls.find((c) => c.method === 'PUT')!
    const pre = (put.body as { cases: { preconditions: Record<string, unknown>[] }[] }).cases[0].preconditions[0]
    expect(pre).toMatchObject({
      check: 'visible',
      value: null,
      attribute: null,
      basis: 'assumption',
      target: { inspection_id: 'ins_1', finding_id: 'f_001' },
    })
  })

  it('Story 5.6: a 422 invalid_plan shows each problem line', async () => {
    renderPanel()
    fireEvent.click(screen.getByRole('button', { name: 'Generate test plan' }))
    await finishJob('resp_gen1', { result_kind: 'test_plan', result_id: 'tp_1', result_version: 1, response_id: 'resp_gen1' })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Edit' })).toBeTruthy())

    backend.nextInvalid = true
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(screen.getByRole('alert').textContent).toMatch(/invalid_plan/))
    const alert = screen.getByRole('alert').textContent ?? ''
    expect(alert).toContain("tc_1 preconditions[0]: text_contains can't read a field's value")
    expect(alert).toContain('tc_1 preconditions[0]: precondition checks the value steps[0] enters')
    expect(backend.latest).toBe(1)
  })
})
