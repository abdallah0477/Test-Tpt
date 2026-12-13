---
title: 'Story 5.5: Test plan panel in the UI'
type: 'feature'
created: '2026-12-13'
status: 'done'
route: 'dispatch'
review_loop_iteration: 0
context: []
baseline_commit: '220259b2a163907baf22a03301a0ba74812ee665'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Epic 5's whole test-design backend (5.1-5.4: generate, edit, clarify, approve) has no UI; the tester can't actually use it.

**Approach:** Add a Test plan panel next to the Scope panel in `InspectionWorkspace`'s side area, reusing the app's existing job/SSE, clarification, Finding-link and optimistic-concurrency patterns rather than inventing new ones.

## Boundaries & Constraints

**Always:**
- Reuse `useJobEvents` for the generate and clarify jobs (same pattern as `useAssistantJob`).
- Reuse `FindingLink`/`FindingLinks.Provider` (already wraps `InspectionWorkspace`) for every Finding reference (FR-16) -- never a new link component.
- Reuse `UsagePanel` as-is for the usage badge -- it is already session-scoped and already covers test_design model calls.
- Edits are a whole-content `PUT` with `If-Match: <version>` (mirrors `useSessionEditing`'s `apiPut(path, body, rev)` pattern); a 409 shows a message and invalidates the query so the next load gets the latest version, exactly like `isRevConflict` / `CONFLICT_MESSAGE` does for Session writes.
- Editing, clarifying and approving only ever act on the plan's latest version. Viewing an older version (via the version picker) is read-only: no Edit/Clarify/Approve controls.
- Approve is enabled only when the viewed version is the latest **and** `assumption_count === 0`.
- Regenerate `frontend/src/api/schema.d.ts` (`npm run gen:types`) before writing any test_design code -- it currently has zero Epic 5 types.

**Never:**
- No diff or restore UI for past versions -- out of scope for this epic (belongs to the versioning epic per `epics.md`'s build-order note).
- No new "usage badge" component.
- No new Finding-link component.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| No plan yet | Scope non-empty, no stored plan | "Generate test plan" enabled; job runs, v1 renders with badges + links | Scope empty -> button disabled |
| View past version | version picker set to v<latest | That version's content shown; Edit/Clarify/Approve hidden | N/A |
| Edit and save | tester edits latest version, clicks Save | `PUT` with `If-Match`; vN+1 replaces the view | 409 -> conflict message, reload latest |
| Clarify | an open assumption exists | "Clarify next assumption" runs a job, renders the question; Answer/Skip behave like `ClarificationPanel` | no open assumptions -> button disabled |
| Approve, blocked | latest version has an open assumption | Approve button disabled | N/A |
| Approve, allowed | latest version, no open assumptions | `POST /approve`; UI shows the recorded G1 | 409 (stale/hash) -> error message, reload |

</frozen-after-approval>

## Code Map

- `frontend/src/api/schema.d.ts` -- stale, missing all Epic 5 paths/schemas; regenerate first (`npm run gen:types`; backend must be importable, same as prior epics' typegen runs).
- `frontend/src/api/types.ts` -- the one place names are aliased from `schema.d.ts`; add `TestPlanVersion`, `TestPlanContent`, `TestCase`, `Precondition`, `ExpectedResult`, `Basis`, `PlanJob`, `TestPlanSummary`, `PlanClarificationTurn`, `ApprovePlanRequest`, `EditPlanRequest`/`EditTestCase`, `Approval`, following the existing `Schemas['...']` alias pattern (see Epic 2/3 sections of this file).
- `frontend/src/api/client.ts` -- reuse `apiGet`/`apiPost`/`apiPut`/`errorCode`/`errorMessage`/`isRevConflict`-equivalent check as-is; no change needed.
- `frontend/src/api/useJobEvents.ts` -- reuse directly for both the generate and clarify jobs.
- `frontend/src/features/assistant/useAssistantJob.ts` -- the start/job/error pattern to mirror (not import) for `useTestPlanJob`.
- `frontend/src/features/assistant/ClarificationPanel.tsx` + `assistantText.ts`'s `openTurn` -- the open/history/answer/skip layout to mirror for the plan clarification loop (turns are keyed by `{tc_id, path}` here, not flat).
- `frontend/src/features/assistant/ResponseSections.tsx` -- `FindingLink` import source.
- `frontend/src/features/session/useSessionEditing.ts` + `frontend/src/features/session/ScopePanel.tsx` -- conflict-handling and panel-layout conventions to mirror.
- `frontend/src/features/inspection/InspectionWorkspace.tsx` -- mount the new panel in the `<aside>` after `<ScopePanel .../>` (~line 145); needs `session`, `inspectionId`, `scopeIds.length` (for the disabled/enabled generate button) passed down.
- `frontend/src/index.css` -- add `.badge-observed` / `.badge-tester_confirmed` / `.badge-assumption` modifiers next to the existing `.badge` rule (~line 226).
- New: `frontend/src/api/testDesign.ts`, `frontend/src/features/test_design/useTestPlanJob.ts`, `frontend/src/features/test_design/useTestPlanEditing.ts`, `frontend/src/features/test_design/TestPlanPanel.tsx`, `frontend/src/features/test_design/TestCaseCard.tsx`, `frontend/src/features/test_design/PlanClarificationPanel.tsx`.

## Tasks & Acceptance

**Execution:**
- [x] `npm run gen:types` -- regenerate `schema.d.ts` -- prerequisite for every other task
- [x] `frontend/src/api/types.ts` -- add Epic 5 type aliases -- the one place types are named
- [x] `frontend/src/api/testDesign.ts` -- `listPlans`, `startPlan`, `planEventsUrl`, `getPlan`, `editPlan` (PUT+If-Match), `startClarify`, `clarifyEventsUrl`, `addPlanClarification`, `answerPlanClarification`, `skipPlanClarification`, `listPlanClarification`, `approvePlan` -- typed calls for every test_design endpoint
- [x] `frontend/src/features/test_design/useTestPlanJob.ts` -- generate-job and clarify-job state, mirroring `useAssistantJob`
- [x] `frontend/src/features/test_design/useTestPlanEditing.ts` -- loads the plan, tracks the viewed version vs. latest, edit mutation with `If-Match`/409 handling, approve mutation
- [x] `frontend/src/features/test_design/TestCaseCard.tsx` -- one case: title/purpose, preconditions/expected with basis badge + `FindingLink`, steps; editable form fields when in Edit mode
- [x] `frontend/src/features/test_design/PlanClarificationPanel.tsx` -- open question + history, Answer/Skip, mirroring `ClarificationPanel`
- [x] `frontend/src/features/test_design/TestPlanPanel.tsx` -- ties it together: generate button/job, version picker, case list, Edit/Save, Clarify, Approve
- [x] `frontend/src/features/inspection/InspectionWorkspace.tsx` -- mount `<TestPlanPanel>` after `<ScopePanel>`
- [x] `frontend/src/index.css` -- basis badge modifiers
- [x] `frontend/src/features/test_design/*.test.tsx` -- cover every I/O matrix row, following `clarificationFlow.test.tsx`'s style

**Acceptance Criteria:**
- Given a generated plan with an open assumption, when the tester views it, then the assumption's badge reads "assumption" and the Approve button is disabled.
- Given the tester resolves the last open assumption (via edit or clarify-answer) and the resulting version is the latest, when they click Approve, then the plan shows as G1-approved and a further edit (creating vN+1) makes Approve unavailable again until that new version is resolved.

## Implementation Notes

Implemented as specified: new `features/test_design/` folder mirroring `assistant`'s job/SSE and
clarification patterns, mounted after `ScopePanel` in `InspectionWorkspace`. `schema.d.ts` was
regenerated against a live backend; all Epic 5 type aliases added to `types.ts`. One pre-existing
latent gap was fixed in passing: `assistantText.ts`'s `MODE_LABEL` was missing `plan_clarification`
(added by Story 5.3's backend work but never reflected here since the schema was stale).

The edit surface intentionally stays narrower than the full `EditTestCase` shape: title, purpose,
and toggling a precondition/expected between `assumption`/`tester_confirmed` are editable; steps
and case add/remove are read-only. This covers both acceptance criteria (resolving the last
assumption via edit or clarify-answer unlocks Approve) without building UI the story never asked
for. There is also no read endpoint for past G1 approvals, so the "Approved (G1)" banner only
persists for the current browser session, not across a reload -- matches the backend's actual
exposed surface (only the POST /approve response carries the approval).

Independently verified (not just the implementing subagent's own report):
- Reviewed every diff against the spec's Boundaries, I/O Matrix, and Tasks -- all match; reverted
  two unrelated stray changes the subagent's `gen:types` run left in
  `frontend/tools/typegen/package.json`/`package-lock.json` (an accidental self-referential `file:`
  dependency the regeneration script doesn't need).
- Found and fixed a real gap myself: nothing stopped the tester from clicking "Clarify next
  assumption" again while a question was already pending an answer -- since the backend's
  `next_open_assumption` only excludes *skipped* turns, not unanswered ones, this would spawn a
  second turn for the same item and orphan the first (the clarification panel only ever shows the
  *last* turn as open). Added `hasOpenTurn` to `useTestPlanEditing.ts` and wired it into the
  Clarify button's `disabled` condition in `TestPlanPanel.tsx`.
- Ran `npm run lint`, `npm run build` and `npm test` myself (directly on Windows -- no Node-version
  workaround was actually needed, contrary to a concern raised in the implementation report): all
  clean, 64/64 tests passing, both before and after my fix.
- Did the real manual browser walkthrough the automated tests don't cover: started the real
  backend (native Windows, with the same pre-existing Windows-only `_fsync_dir` limitation
  monkeypatched for this throwaway dev run only, never committed) and the real Vite dev server,
  started a real `ollama serve`, seeded one real Session + Inspection via the project's own test
  fixture (`tests/samples.sample_inspection`) through the real `store` module (not fabricated
  JSON), then drove the whole flow in an actual Chrome tab: generate (real model call, 2 cases
  with basis badges and working `FindingLink`s) -> clarify (real question, answered, basis
  upgraded to "tester confirmed" with `value` correctly preserved) -> edit (toggled the second
  case's assumption via the checkbox, Approve correctly went from disabled to enabled) -> approve
  (G1 recorded, "Approved (G1) at ..." banner shown) -> version picker (switching to v1 correctly
  hid Edit/Clarify/Approve with a "viewing an older version" notice). Confirmed the Clarify-button
  fix live: the button was disabled the instant a question appeared, before my fix would have let
  it be re-clicked. Stopped all three processes and deleted the seeded throwaway data afterward
  (`data/` is gitignored, untouched by git status either way).

## Spec Change Log

## Review Triage Log

## Design Notes

**Version picker vs. edit/clarify/approve.** The picker is a plain `<select>` of `versions` (from `TestPlanVersion.versions`) that re-fetches `GET /plans/{tp_id}?version=N` into a local "viewed version" state, separate from "latest version" (`versions[versions.length - 1]`). Edit/Clarify/Approve controls render only when `viewedVersion === latestVersion`; switching the picker to an older number just swaps the read-only display, same idea as switching `flow.shownId` for Inspections in `App.tsx`.

**Turn keying.** `PlanClarificationTurn` carries its own `{tc_id, path}`; `PlanClarificationPanel` does not need to know which case/item it targets beyond what the turn already says -- it just renders `turn.question` and posts `turn.clr_id` to answer/skip, same shape as `ClarificationPanel` already does with `ClarificationTurn`.

## Verification

**Commands:**
- `npm run gen:types` -- expected: `schema.d.ts` regenerates with Epic 5 paths/schemas present
- `npm run lint` -- expected: clean
- `npm run build` -- expected: `tsc -b` passes (no type errors)
- `npm test` -- expected: all tests pass, including new `test_design` tests

**Manual checks (if no CLI):**
- Launch the dev server and the backend, walk through generate -> edit -> clarify -> approve in a real browser before reporting done (per house convention for UI changes).
