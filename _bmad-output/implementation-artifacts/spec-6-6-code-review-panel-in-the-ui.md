---
title: 'Story 6.6: Code review panel in the UI'
type: 'feature'
created: '2026-12-14'
status: 'done'
route: 'dispatch'
review_loop_iteration: 0
context: ['{project-root}/_bmad-output/implementation-artifacts/epic-6-context.md']
baseline_commit: '4b930884b94b27d265fb54eab0d59d140973ae58'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Generation, clarification of unrenderable checks, validation, live verification, locator swaps and G2 exist only as API calls; the tester can't do any of it in the UI, and the UI also forgets G1 approval on reload.

**Approach:** A Code panel directly below the Test plan panel covering generate → clarify → validate → verify → swap → approve, plus two read-only fields on the test plan response so the UI knows the plan is approved and whether a check still needs clarifying.

## Boundaries & Constraints

**Always:**
- `TestPlanVersion` gains `approved: bool` (a G1 approval for this tp_id, version and hash, via `utils/gates`) and `unrenderable: [{tc_id, path}]` (`utils/code_render.unrenderable`). The plan panel's "Approved (G1)" state comes from `approved`, so it survives reload.
- "Clarify" is enabled when an open assumption or an unskipped unrenderable item exists and no turn is open. A clarify job ending `result_kind "clarification_turn"` reloads the turns (no `addPlanClarification`); `"clarification"` behaves as today.
- Generate is enabled only when the latest plan version is `approved`. A 409 `not_renderable` starts that plan's clarification, so the question appears in the plan panel.
- Code panel: version picker (older versions read-only), read-only file tabs with line numbers; members table with name, Finding link, locator `expr`, stored and live match counts, and a dropdown of that Finding's candidates (swap sends If-Match); warnings; a note when the code came from an older plan version than the latest.
- Validate (synchronous; busy state) and Verify on page (SSE progress; after `job_done` re-read the records — done does not mean passed). Problems list; clicking one opens its file and highlights the line. Browser time labelled "Browser time"; no model usage badge.
- Approve (G2) is enabled only on the latest version when its latest static and live records both passed; `approved` shows a badge. An "Expand" toggle widens the code view.
- Server errors are shown with their message; `version_conflict` reloads. API types come only from a regenerated `schema.d.ts`.

**Never:** edit code text; change codegen, gates or Runner behaviour; add a UI library or syntax highlighter; run tests (Epic 7).

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Plan not approved | latest plan unapproved | Generate disabled, reason shown | N/A |
| Reload | approved plan and approved code | both still show approved | N/A |
| Not renderable | Generate → 409 | clarification question appears; answering makes a new plan version needing G1 | message shown |
| Happy path | generate, validate, verify, approve | badge; counts shown per member | N/A |
| Live failure | a locator matches 0 or 2 | problem listed and linked to file/line; Approve locked | N/A |
| Swap | pick another candidate | new version shown, no records, Approve locked | 409 → reload + message |
| Old version | pick v1 of 2 | read-only; no swap, validate, verify or approve | N/A |
| Job fails | verify job_failed or request error | message; buttons usable again | shown |

</frozen-after-approval>

## Code Map

- `backend/app/v1/test_design/{schemas,routes}.py` -- the two fields; set them wherever `TestPlanVersion`/`TestPlanEditResult` is built (`_version`, edit, answer). Test in `backend/tests/test_test_design.py`.
- `frontend/src/api/schema.d.ts` -- regenerate (`npm run gen:types`; see `frontend/tools/typegen/gen.mjs` for its source); `types.ts` aliases; new `api/codegen.ts` (mirror `testDesign.ts`; events URL `/codegen/events/{job_id}`).
- `frontend/src/features/test_design/TestPlanPanel.tsx`, `useTestPlanEditing.ts`, `useTestPlanJob.ts` -- approved/unrenderable, clarify rules, `clarification_turn`; render the Code panel after the plan, giving it tpId, latest plan and a `startClarify` callback.
- `frontend/src/features/codegen/` (new) -- `CodePanel.tsx`, `CodeFiles.tsx`, `MembersTable.tsx`, `useCode.ts`. Reuse `FindingLink`, `AssistantProgress`, `useJobEvents`, `errorMessage`, `problemLines` style; candidates come from the Inspection the workspace already loads.
- `frontend/src/index.css` -- plain CSS in the existing style.
- `frontend/src/features/codegen/codeFlow.test.tsx` (new), following `testPlanFlow.test.tsx`.

## Tasks & Acceptance

**Execution:**
- [x] backend -- two fields + tests.
- [x] frontend api -- types, `codegen.ts`.
- [x] plan panel -- approval, clarify changes.
- [x] codegen feature + CSS.
- [x] Vitest -- every matrix row.

**Acceptance Criteria:**
- Given an approved plan, when the tester generates, validates, verifies and approves, then no step needs a tool outside the UI.

## Verification

**Commands:**
- `npm test`, `npm run lint`, `npx tsc -b` -- all pass.
- backend in Linux: `uv run pytest -q`; `uv run ruff check . ../contracts`.

**Manual checks:**
- Live UI run on a copy of `data/`: generate → validate → verify → swap → approve, and one `not_renderable` clarification.

## Implementation Notes

- Implemented by a dispatched subagent from this spec only; verified against a snapshot (`git stash create` → `9a3032738f71686de793290e022eb81c4ff56884`) plus copies of the untracked files.
- Verification: `npm test` 91 passed, `npm run lint` and `npx tsc -b` clean; backend in Linux 349 passed, 2 skipped; ruff clean. The subagent's headless-browser run on a copy of `data/` covered generate, validate, verify, swap, approve, reload and one `not_renderable` clarification, and found one bug (stale refusal message), fixed and tested.
- Choices kept: "Clarify next check" label when only unrenderable checks remain; "Approve (G2)" disabled once approved; the "Approved (G1)" time shows only in the page session that approved.
- Not checked live: a locator matching 0 or 2, and click-to-highlight of a problem line (tests only).
- `npm run gen:types` on Windows can add a `frontend: file:../..` self-dependency to `frontend/tools/typegen/package.json`; revert it if it appears.
- Manual UI testing by the tester is pending.
