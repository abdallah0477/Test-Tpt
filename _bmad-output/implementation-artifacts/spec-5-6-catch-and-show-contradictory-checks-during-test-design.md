---
title: 'Story 5.6: Catch and show contradictory checks during test design'
type: 'bugfix'
created: '2026-12-13'
status: 'done'
route: 'dispatch'
review_loop_iteration: 0
context: ['{project-root}/_bmad-output/implementation-artifacts/epic-5-context.md']
baseline_commit: '4b930884b94b27d265fb54eab0d59d140973ae58'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** A real plan's precondition "the username field is visible and can be filled" carried the check `text_contains "user"` — the value a later step fills in — so the generated test fails before step 1. Validation allowed it, the tester confirmed it without ever seeing the check (the clarification panel shows only the question, the card shows raw `text_contains — user`), and the UI can't change a check, only its wording.

**Approach:** Two new validation rules shared by the 5.1 draft retry and 5.2 edits; a plain-words sentence for every check, shown in the case card and under an open plan clarification; check kind/attribute/value editable in Edit mode; and a 422's problem list shown to the tester.

## Boundaries & Constraints

**Always:**
- Rule A: `text_contains` on a Finding whose tag is `input`, `textarea` or `select` is a problem ("use value_equals for a field's value, or visible"); `contenteditable` elements and every other tag keep `text_contains`.
- Rule B: a precondition whose check is `value_equals`, `text_contains`, or `attribute_equals` with attribute `value`, is a problem when a `fill`/`select` step of the same case targets the same Finding with the same `value` ("precondition checks the value steps[i] enters; check the field before it is filled, e.g. visible").
- Both rules run where `check_problem` runs today: `case_problems` (draft → retry/withhold, AD-7) and `build_edit_case` (edit → 422 `invalid_plan` with `{tc_id, path, message}`). 5.3's answer path already goes through `apply_edit`, so it inherits them.
- Stored versions are never rewritten; approval (`/approve`) and codegen are unchanged.
- Changing a check's kind, attribute or value in Edit mode unticks "Tester confirmed" (basis back to `assumption`), so confirming is always about the check shown.

**Never:** change contracts or API shapes (`EditPrecondition` already carries `check/attribute/value`; no `schema.d.ts` regeneration); let the tester change a check's target Finding or a step; touch `v1/codegen`, gates or 5.4 approval.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Draft, rule A | model returns `text_contains` on a text input | case retried with the problem fed back; withheld if still failing | withheld notice (existing) |
| Draft, rule B | precondition `value_equals "user"` + later `fill "user"` on the same Finding | same as above | same |
| Allowed | `text_contains` on a button/link/heading; precondition `value_equals ""` before `fill "user"` | accepted | N/A |
| Edit, rule A/B | PUT with such an item | nothing stored | 422 `invalid_plan`, problem at `preconditions[i]`/`expected[i]` |
| Legacy plan | stored v5 has a rule-A item; tester answers a clarification | refused, v5 untouched | 422 `invalid_plan`; UI lists each problem `tc_id path: message` |
| Fix in UI | Edit mode: change that check to `visible`, save | new version; item basis `assumption` until re-confirmed | N/A |

</frozen-after-approval>

## Code Map

- `backend/app/v1/test_design/plan.py` -- `check_problem` (add rule A; `finding.tag` test, not `is_text_field`, which includes contenteditable); new `precondition_problem(finding_id, check, attribute, value, steps)` returning a message or None (steps as `(action, finding_id, value)` so draft `DraftStep.finding_id` and edit `TestStep.target.finding_id` both fit); call it in `case_problems` (preconditions loop) and `build_edit_case` (`build_checks("preconditions", …)` — pass the case's steps).
- `backend/app/v1/test_design/prompts.py` -- one line in the plan-draft instructions stating rules A and B, so fewer retries are needed.
- `frontend/src/features/test_design/checkSentence.ts` (new) -- `checkSentence(item, targetName?)`: visible → "‹t› is visible", hidden, enabled, disabled, checked → "‹t› is checked", unchecked → "‹t› is not checked", text_contains → "‹t› contains the text “v”", value_equals → "‹t› has the value “v”", attribute_equals → "‹t› has a›=“v”", url_contains → "the page URL contains “v”"; untargeted ‹t› = "the page"; no check → "not checked automatically (note)". Name via the existing finding lookup used by `FindingLink` (`ResponseSections.tsx`), else the finding_id.
- `frontend/src/features/test_design/TestCaseCard.tsx` -- `CheckRow`: description, then "Check: ‹sentence›" + `FindingLink`; in Edit mode (editable rows only) a check-kind `<select>` (preconditions also offer "none (note only)"), an attribute input only for `attribute_equals`, a value input only for value checks; any change sets basis `assumption`.
- `frontend/src/features/test_design/PlanClarificationPanel.tsx` + `TestPlanPanel.tsx` -- pass the latest plan content; under the open question show "Check that will run: ‹sentence›" for the turn's `{tc_id, path}` (skip silently if it no longer resolves).
- `frontend/src/api/client.ts` -- `problemLines(error): string[]` from `details.problems` (`"tc_1 preconditions[0]: message"`); `useTestPlanEditing.ts` appends them to save/answer error messages.
- Tests: `backend/tests/test_test_design.py` (reuse `case`, `dc`, `dp`, `estep`, `echeck`, `edit`, `one_plan` helpers); `frontend/src/features/test_design/testPlanFlow.test.tsx` (existing render/edit patterns).

## Tasks & Acceptance

**Execution:**
- [x] `backend/app/v1/test_design/plan.py`, `prompts.py` -- rules A and B in draft and edit paths.
- [x] `backend/tests/test_test_design.py` -- every I/O matrix row except "Fix in UI"; rule B does not fire for a different value, a different Finding, or an expected result.
- [x] `frontend/src/features/test_design/checkSentence.ts` + unit tests for every check kind and the untargeted/no-check forms.
- [x] `TestCaseCard.tsx`, `PlanClarificationPanel.tsx`, `TestPlanPanel.tsx`, `api/client.ts`, `useTestPlanEditing.ts` -- display, editing, problem list.
- [x] `testPlanFlow.test.tsx` -- card shows the sentence; open question shows "Check that will run"; changing a check kind unticks "Tester confirmed" and the PUT body carries the new check; a 422 `invalid_plan` shows each problem line.

**Acceptance Criteria:**
- Given the real-plan shape (precondition `text_contains "user"` on a username input, later `fill "user"`), when it is drafted, edited or answered, then it is refused by rule A and, if switched to `value_equals "user"`, by rule B.
- Given `observed` items, when Edit mode renders, then they stay read-only (existing rule).

## Verification

**Commands:**
- backend, in Linux (`store._fsync_dir` fails natively on Windows at baseline): `uv run pytest -q` -- expected: all pass; `uv run ruff check . ../contracts` -- clean; `ruff format --check` on touched files only (`plan.py` is already unformatted at baseline — format only the lines you change, do not reformat the file).
- frontend: `npm test`, `npm run lint`, `npx tsc -b` -- expected: all pass.

## Implementation Notes

- Implemented by a dispatched subagent from this spec only. `baseline_commit` is HEAD, but Story 6.1's uncommitted work sat on top of it, so verification diffed against a working-tree snapshot taken just before dispatch (`git stash create` → `5569f838cf15448f28e9bf37c63d09ac66766102`; no stash entry, no files changed). 5.6 touched only: `backend/app/v1/test_design/{plan,prompts}.py`, `backend/tests/test_test_design.py`, `frontend/src/api/client.ts`, `frontend/src/features/test_design/{TestCaseCard,PlanClarificationPanel,TestPlanPanel}.tsx`, `useTestPlanEditing.ts`, `testPlanFlow.test.tsx`, `frontend/src/index.css`, new `checkSentence.ts` + `checkSentence.test.ts`. The 6.1 files were untouched.
- Subagent choice kept: picking "none (note only)" or `url_contains` drops the item's target (the stored contract rejects a target there); choosing another kind restores the stored target. The tester still can never pick a different Finding.
- Fixed in verification: `checkSentence` described an untargeted `visible`/`hidden` check as "the page is visible". It now says `the text “v” is visible on the page` (matching 6.1's `get_by_text(value)` rendering), or, with no value, that an element that wasn't inspected is visible with no text to look for (the case 6.1 refuses as `not_renderable`). Unit test added.
- Verification: backend in a `python:3.12-slim` container — 256 passed, 2 skipped (pre-existing `RUN_OLLAMA_TESTS`); `ruff check` clean; the only `ruff format` difference in `plan.py` is the pre-existing `recomputed_basis` signature. Frontend: `npm test` 80/80, `npm run lint` clean, `npx tsc -b` clean. Every I/O matrix row has a passing test.
- Real data (throwaway backend on a copy of `data/`): re-saving plan `tp_01M9REFJ…` v5 unchanged → 422 `invalid_plan` listing rule A and rule B for all 4 preconditions; the same plan with those preconditions switched to `visible` → 200, v6, basis recomputed to `observed`.
