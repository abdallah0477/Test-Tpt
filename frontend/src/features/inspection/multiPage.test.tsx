// Story 6.7 through the whole App: inspect the current page, approve a blocked site, keep a page
// list, and follow a plan's references from one page to another.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../../App'
import type { Inspection, Session, TestPlanContent } from '../../api/types'
import { FakeEventSource } from '../../test/fakeEventSource'
import { fixtureFindings, fixtureInspection } from '../../test/fixtures'

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const page = (inspectionId: string, url: string): Inspection => ({
  ...fixtureInspection,
  inspection_id: inspectionId,
  session_id: 'ses_1',
  requested_url: url,
  final_url: url,
})
const inspections: Record<string, Inspection> = {
  ins_1: page('ins_1', 'http://site.test/login'),
  ins_2: page('ins_2', 'http://site.test/account'),
}
const [first, second] = fixtureFindings
const ref = (inspection_id: string, finding_id: string) => ({ inspection_id, finding_id })
const scopeOf = (inspectionId: string) => ({ inspection_id: inspectionId, refs: [ref(inspectionId, first.finding_id)] })

const content: TestPlanContent = {
  inspection_id: 'ins_1',
  more_inspection_ids: ['ins_2'],
  goal: 'test the workflow',
  cases: [
    {
      tc_id: 'tc_1',
      title: 'Across two pages',
      purpose: '',
      preconditions: [],
      steps: [
        { action: 'click', target: ref('ins_1', first.finding_id), value: null },
        { action: 'click', target: ref('ins_2', second.finding_id), value: null },
      ],
      expected: [
        { target: ref('ins_2', second.finding_id), description: null, check: 'visible', attribute: null, value: null, basis: 'observed' },
      ],
    },
  ],
}

let session: Session
let blocked: string[]
let shownId: string
let posts: { url: string; body: unknown }[]

function fetchMock(input: string, init?: RequestInit) {
  const method = init?.method ?? 'GET'
  const path = input.split('?')[0]
  const body = init?.body ? JSON.parse(init.body as string) : undefined
  if (method !== 'GET') posts.push({ url: `${method} ${path}`, body })

  if (path === '/api/v1/inspection/current') return Promise.resolve(json(200, inspections[shownId]))
  if (path === '/api/v1/inspection/blocked') return Promise.resolve(json(200, { session_id: 'ses_1', origins: blocked }))
  if (path === '/api/v1/inspection/approve-origin') {
    blocked = []
    return Promise.resolve(json(200, { session_id: 'ses_1', origins: blocked }))
  }
  if (path === '/api/v1/inspection/inspect-current') {
    return Promise.resolve(json(202, { session_id: 'ses_1', inspection_id: 'ins_9', job_id: 'ins_9', queue_position: 0 }))
  }
  const ins = /^\/api\/v1\/inspection\/(ins_\d)$/.exec(path)
  if (ins) return Promise.resolve(json(200, inspections[ins[1]]))
  if (path === '/api/v1/session/ses_1') return Promise.resolve(json(200, session))
  if (path === '/api/v1/session/ses_1/inspections') {
    return Promise.resolve(
      json(
        200,
        Object.values(inspections).map((i) => ({
          inspection_id: i.inspection_id,
          requested_url: i.requested_url,
          captured_at: i.captured_at,
          status: i.status,
          counts: i.counts,
        })),
      ),
    )
  }
  if (method === 'POST' && path === '/api/v1/session/ses_1/pages') {
    session = { ...session, rev: 2, pages: [...(session.pages ?? []), body] }
    return Promise.resolve(json(200, session))
  }
  if (method === 'DELETE') {
    session = { ...session, rev: 3, pages: (session.pages ?? []).filter((p) => !path.endsWith(p.inspection_id!)) }
    return Promise.resolve(json(200, session))
  }
  if (path === '/api/v1/test_design/plans') {
    const summary = { tp_id: 'tp_1', latest_version: 1, created_at: '2026-12-14T10:00:00Z', inspection_id: 'ins_1' }
    return Promise.resolve(json(200, [{ ...summary, more_inspection_ids: ['ins_2'], case_count: 1, assumption_count: 0 }]))
  }
  if (path === '/api/v1/test_design/plans/tp_1') {
    return Promise.resolve(
      json(200, {
        tp_id: 'tp_1',
        version: 1,
        versions: [1],
        session_id: 'ses_1',
        created_at: '2026-12-14T10:00:00Z',
        created_by: 'assistant',
        derived_from: [],
        content_sha256: 'h',
        content,
        approved: true,
        unrenderable: [],
      }),
    )
  }
  if (path === '/api/v1/test_design/plans/tp_1/clarification' || path === '/api/v1/codegen/code') {
    return Promise.resolve(json(200, []))
  }
  return Promise.resolve(json(404, { error: { code: 'not_found', message: 'not found', details: null } }))
}

beforeEach(() => {
  window.localStorage.setItem('wta.session_id', 'ses_1')
  session = { session_id: 'ses_1', rev: 1, goals: [], scope: scopeOf('ins_1'), pages: [], clarification: [], actionable: false }
  blocked = []
  shownId = 'ins_1'
  posts = []
  FakeEventSource.instances = []
  vi.stubGlobal('EventSource', FakeEventSource)
  vi.stubGlobal('fetch', vi.fn(fetchMock))
})

afterEach(() => {
  cleanup()
  window.localStorage.clear()
  vi.unstubAllGlobals()
})

function renderApp() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>,
  )
}

describe('multi-page plans', () => {
  it('offers a blocked site and approves it', async () => {
    blocked = ['https://pay.test']
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: 'Approve https://pay.test' }))
    await screen.findByText(/Repeat the navigation in the browser/)
    expect(posts).toContainEqual({
      url: 'POST /api/v1/inspection/approve-origin',
      body: { session_id: 'ses_1', origin: 'https://pay.test' },
    })
    expect(screen.queryByRole('button', { name: 'Approve https://pay.test' })).toBeNull()
  })

  it('inspects the current page, and retrying a failure does not load a URL', async () => {
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: 'Inspect current page' }))
    await waitFor(() => expect(FakeEventSource.find('ins_9')).toBeDefined())
    act(() =>
      FakeEventSource.find('ins_9')!.emit({
        event: 'job_failed',
        job_id: 'ins_9',
        step: 'import',
        status: 'failed',
        ts: '2026-12-14T10:00:00Z',
        data: { error: { code: 'origin_not_approved', message: 'not approved', details: null } },
      }),
    )
    fireEvent.click(await screen.findByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(posts.filter((p) => p.url === 'POST /api/v1/inspection/inspect-current')).toHaveLength(2))
    expect(posts.some((p) => p.url.includes('retry'))).toBe(false)
  })

  it('adds the shown page to the list and removes it again', async () => {
    renderApp()
    fireEvent.click(await screen.findByRole('button', { name: 'Add page to plan' }))
    await screen.findByRole('button', { name: 'Remove page 1 from the plan' })
    expect(posts[0]).toEqual({ url: 'POST /api/v1/session/ses_1/pages', body: scopeOf('ins_1') })
    await screen.findByRole('button', { name: 'http://site.test/login' })
    fireEvent.click(screen.getByRole('button', { name: 'Remove page 1 from the plan' }))
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Remove page 1 from the plan' })).toBeNull())
  })

  it('shows the plan of the listed pages only', async () => {
    session = { ...session, pages: [scopeOf('ins_1')] } // the stored plan has two pages
    renderApp()
    await screen.findByRole('button', { name: 'Generate test plan' })
    expect(screen.queryByText('Across two pages')).toBeNull()
  })

  it('links a reference on another page and switches to it, keeping the plan; code can be generated', async () => {
    session = { ...session, pages: [scopeOf('ins_1'), scopeOf('ins_2')] }
    renderApp()
    const plan = (await screen.findByText('Across two pages')).closest('li')!
    const links = await within(plan).findAllByRole('button', { name: /\(page 2\)$/ })
    expect((screen.getByRole('button', { name: 'Generate code' }) as HTMLButtonElement).disabled).toBe(false)

    fireEvent.click(links[0])
    await screen.findByText('ins_2', { selector: 'dd' })
    // the same plan is shown, and the reference back to page 1 is now the one on another page
    const again = (await screen.findByText('Across two pages')).closest('li')!
    await within(again).findByRole('button', { name: /\(page 1\)$/ })
    expect(screen.getByRole('button', { name: /^Get suggestions/ })).toBeDefined() // the Finding is open
  })
})
