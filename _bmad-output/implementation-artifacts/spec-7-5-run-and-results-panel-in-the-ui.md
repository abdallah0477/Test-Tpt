---
title: 'Story 7.5: Run and results panel in the UI'
type: 'feature'
created: '2026-12-14'
status: 'done'
route: 'dispatch'
review_loop_iteration: 0
baseline_commit: '0a31c8c'
context: ['{project-root}/_bmad-output/implementation-artifacts/epic-7-context.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Approving, running, reviewing and revising exist only as API calls, and the plan editor can't change steps or add and remove checks.

**Approach:** A Run panel under the Code panel covering G3, run, results, feedback, revision and rerun, and a fuller plan editor (decided with the tester).

## Boundaries & Constraints

**Always:**
- "Approve to run (G3)", "Run tests" and "Approve rerun (G4)" are each enabled only when allowed, and stay right after a reload (the API reports G3 and unused G4).
- "Reuse my login" option, off by default; test checkboxes for reruns.
- Progress over SSE; starting a run opens the live browser view; a reload reattaches to a running run.
- Per test: pass/fail, duration, failed step, message, stack (collapsed), screenshot, trace download or why there is none.
- Earlier runs of this code, across its versions, newest first. The version picked in the Code panel can be approved, run and rerun, older ones too.
- Per test: a feedback box, "Propose a revision", the marked proposal with Accept and Discard, its usage badge. After accepting, say that the plan needs approval again.
- In the plan editor the tester can add, remove, reorder and change steps (action, element, value), and add and remove preconditions and expected results (element, check, value). Elements come from the plan's pages; 5.2's rules and messages apply on save.
- "Edit" on a proposal means accept it, then adjust it in that editor.
- Browser time is labelled apart from model time. Server errors show their message.

**Never:** change gates or run behaviour beyond the two read fields; a UI library.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|---|---|---|---|
| First run | G2 done | G3, run, results | N/A |
| Reload | approved or running | same state | N/A |
| Rerun | after a run | G4, then run chosen tests | N/A |
| Failed test | result | step, screenshot, stack | N/A |
| Feedback to rerun | accept proposal | G1 → code → G2 → G3 | N/A |
| Refused | 403, 409 or 503 | message, buttons usable | shown |
| Older code version | picked | can be approved and run | needs G2 |
| Edit steps | add, remove, change | saved as a new version needing G1 | 422 lists each problem |

</frozen-after-approval>

## Code Map

- `frontend/src/features/test_design/TestPlanPanel.tsx` ~306 renders `CodePanel`; `codegen/useCode.ts` holds the shown version (query key `['code', tpId]`).
- `features/test_design/{TestCaseCard,TestPlanPanel,useTestPlanEditing}.tsx` -- steps are read-only today; `PUT /plans/{tp_id}` already takes whole cases, so no new route.
- New `features/execution/`, `api/execution.ts`; aliases in `api/types.ts`; `useJobEvents`, `AssistantProgress`, `UsageBadge`, `shell/BrowserView.tsx` (internal open state).
- `backend/app/v1/execution/routes.py` -- add G3 and unused-G4 flags (`gates.approved_version`); runs list is per version.
- Tests: copy `codegen/codeFlow.test.tsx` with `test/fakeEventSource.ts`.

## Tasks & Acceptance

**Execution:**
- [x] `backend/` -- read fields, with tests.
- [x] `frontend/` -- panel, plan editor and CSS; Vitest per matrix row.
- [x] A headless-browser run in the real containers on a copy of `data/`.

**Acceptance Criteria:**
- Given approved code, when the tester follows run → feedback → accept → re-approve → run → rerun, then no step needs a tool outside the UI.

## Implementation Notes

- The two read fields are `GET /execution/approvals?code_id=&version=` -> `{approved, rerun_approved}`: they are needed before a version has any run.
- "Edit" and "Accept" are disabled while the plan editor is open, so saving a draft can't overwrite an accepted revision.
- A revision that adds or changes a check leaves it an `assumption` (7.3), so G1 needs it confirmed in the editor first; the panel says so.
- Open: clarification turns are keyed by item position, so removing a precondition or expected result can move an open or skipped turn onto its neighbour.
- Verified 2026-12-14: 109 Vitest, `tsc -b`, lint; 438 backend tests (2 skipped) and ruff in Linux Docker; headless run of run -> feedback -> accept -> re-approve -> run -> rerun in the real containers on a copy of `data/`.

- Fixed after review: clarification turns were addressed by position, so removing a check in the editor moved a question onto its neighbour. Saved edits now move turns with their checks and drop those of removed checks (tests added).
- Independent check: backend and contracts 440 passed, 2 skipped, ruff clean; frontend 109 passed, lint and `tsc -b` clean; runner unchanged since 65 passed. Whole-epic run in the real containers on a copy of `data/`: G3, run, feedback, accept, G1, generate, verify, G2, G3, run, G4 rerun; login reuse through the app with a cookie site, no cookie value in data, exchange or logs.

- Epic 7 manual test guide run by Claude in Chrome at the tester's request, on a copy of `data/`: all 12 steps passed; login reuse was not part of that browser run.

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- `npm test`, `npm run lint`, `npx tsc -b`
- backend in Linux Docker: `uv run pytest -q`, `uv run ruff check . ../contracts`
