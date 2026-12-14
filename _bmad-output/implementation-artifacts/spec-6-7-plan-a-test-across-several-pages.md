---
title: 'Story 6.7: Plan a test across several pages'
type: 'feature'
created: '2026-12-14'
status: 'done'
route: 'dispatch'
review_loop_iteration: 0
context: ['{project-root}/_bmad-output/implementation-artifacts/epic-6-context.md']
baseline_commit: '3ff31244f279b9029994b0976e57a58c9d119495'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** A plan uses the Findings of one Inspection, so a test can check the next page of a workflow but can't click or fill anything on it.

**Approach:** The tester inspects each page (including one reached by hand, without reloading it), collects one Scope per page, and drafts, edits, clarifies and approves one plan across them.

## Boundaries & Constraints

**Always:**
- "Inspect current page" captures the newest open tab of the Session's Runner browser without navigating, and stores a new Inspection with that page's address. An unapproved origin stores nothing.
- The browser stays usable by hand between jobs (clicking, typing, submitting).
- When a page navigation is blocked for an unapproved origin, the UI shows that origin and offers to approve it. Approving records G0 and takes effect in the open browser; the tester then repeats the navigation. Blocked subresources (ads, fonts) are not offered.
- The Session keeps an ordered list of page Scopes, one per Inspection (adding the same Inspection replaces its entry); the first is the start page. With no list, the single Scope is a one-page plan, as today.
- Every target is a Finding in one of the plan's Scopes and is checked against its own Inspection. The model sees page-unique ids. A precondition with a check targets the start page or is untargeted.
- If the pages' Findings don't fit the prompt budget, draft and clarify are refused, saying how many don't fit; nothing is dropped silently.
- Stored plans, hashes and approvals stay valid: new content fields are omitted at their default.
- Until 6.8, generating code from a multi-page plan is refused with a clear message; one-page generation is unchanged.

**Never:** crawl or navigate on the tester's behalf; multi-page code, validation or live verify (6.8); run tests; multi-page Scope summaries.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|---|---|---|---|
| Hand-reached page | form submitted by hand, Inspect current page | Findings of the page as shown; no reload | N/A |
| Blocked site | click a link to an unapproved origin | origin offered; after approval it loads | nothing inspected before |
| Two-page plan | two pages added | cases act on both; G1 approval works | N/A |
| Too many Findings | budget exceeded | no job | 409 with the overflow |
| Generate, multi-page | approved two-page plan | button disabled with the reason | API 409 |
| Old one-page plan | stored before 6.7 | opens, approval holds, same code | N/A |

</frozen-after-approval>

## Code Map

- `contracts/src/contracts/models.py` -- `Scope` 182 (reuse per page); `Session` 244-261 add page list; `TestPlanContent` 423-442 keep `inspection_id` as start page, add optional `more_inspection_ids` (omit when empty, as `Member.swapped` 510).
- `contracts/src/contracts/runner_api.py` -- `InspectRequest` 21: current-page mode returning the actual URL; blocked-origin and allow-origin shapes.
- `runner/app/worker.py` -- idle loop blocks on `queue.get()` (110), so route handlers probably don't run during hand navigation: prove with a test, then pump. `_session`/`guard` 144-183: record blocked top-level navigations, accept new origins between jobs. `pages[0]` (202) becomes the newest tab for current-page jobs.
- `runner/app/inspect_page.py` -- `inspect` 163: split `goto` (198-224) from capture (226-279). `api.py` 64-75 new endpoints.
- `backend/app/utils/` -- `runner_client` 90 (gate on the reported origin before storing); `gates.record`; `prompting` 44, 59, 83-127 (drops silently at 98); `agent_loop` 118, 179, 274 (refs across Inspections).
- `backend/app/v1/inspection/{routes,jobs}.py` -- inspect-current beside `reinspect` 86; blocked list and approve-origin routes. `session/routes.py` `set_scope` 147 -- page list routes.
- `backend/app/v1/test_design/` -- `routes.py` 128-185, 243, 297, 384 load all inspections, list them in `derived_from`; `plan.py` 129, 249, 263, 344-505 key by (inspection, finding); `prompts.py` 45-94 (clarify sends every finding: limit to the Scopes).
- `backend/app/v1/codegen/routes.py` -- refuse multi-page at generate (152).
- `frontend/src/` -- `inspection/{useInspectionFlow,InspectionWorkspace}`, `session/{scopeOps,useSessionEditing,ScopePanel}`, `test_design/TestPlanPanel.tsx` 49 (filters plans by one inspection), `assistant/findingLinks.ts` 27 (refs from other pages must link and switch page), `codegen/CodePanel.tsx`.

## Tasks & Acceptance

**Execution:**
- [x] `runner/` -- hand navigation between jobs, current-page inspect, blocked-origin report and allow; real-browser tests.
- [x] `contracts/`, `backend/app/utils/` -- shapes, prompting, agent loop.
- [x] `backend/app/v1/{inspection,session,test_design,codegen}` -- routes and logic above; pytest for each matrix row.
- [x] `frontend/` -- Inspect current page, blocked-site prompt, page list, cross-page links; regenerate types; Vitest.
- [x] `ARCHITECTURE-SPINE.md` (AD-11, AD-12, AD-19), `runner/README.md` -- record the change.

**Acceptance Criteria:**
- Given a two-page workflow, when the tester inspects both pages, adds them and drafts, edits and approves the plan, then no step needs a tool outside the UI.
- Given data stored before this story, when loaded, then hashes and approvals are unchanged.

## Implementation Notes

- Model ids across pages: page 1 keeps its finding_ids, page n's `f_002` is `f_(n-1)002` (`LoopScope`, `utils/agent_loop.py`). Stored claim text writes them as `f_002 (page 2)`. One-page draft prompts are unchanged.
- The over-budget refusal applies to one-page plans too (nothing is dropped silently). Plan clarification now sends the plan's page Scopes plus every targeted Finding, not the whole Inspection.
- Routes added: `POST`/`DELETE /api/v1/session/{id}/pages`, `POST /api/v1/inspection/inspect-current`, `GET /api/v1/inspection/blocked`, `POST /api/v1/inspection/approve-origin`.
- A dialog opened by hand between jobs waits for the tester; a job that starts while it is open dismisses it.
- Verified 2026-12-14: backend and contracts 368 passed, 2 skipped, ruff clean; runner 47 passed, ruff clean (Linux Docker); frontend 96 passed, lint, `tsc -b` and build clean. The manual check on a copy of `data/` has not been run.
- Independent re-run of all suites and a diff review gave the same results. The tester's manual UI test passed; no code-review stage, at the tester's request.

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- backend and contracts in Linux Docker: `uv run pytest -q`, `uv run ruff check . ../contracts`
- `runner`: `uv run pytest -q`
- `frontend`: `npm test`, `npm run lint`, `npx tsc -b`

**Manual checks:**
- On a copy of `data/`: inspect a page, reach the next by hand, inspect it, and approve a two-page plan.
