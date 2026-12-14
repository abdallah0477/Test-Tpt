---
title: 'History panel in the UI'
type: 'feature'
created: '2026-12-14'
status: 'done'
baseline_commit: 'NO_VCS'
route: 'dispatch'
review_loop_iteration: 0
context: ['{project-root}/_bmad-output/implementation-artifacts/epic-9-context.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Version lists, diffs, restores and averages exist only as API calls.

**Approach:** A History view for the test plan and for the code (list, compare two with added and removed lines marked, restore one), and the session and page averages in the usage panel.

## Boundaries & Constraints

**Always:**
- The version list shows number, time, creator, "restored from vN" / derived-from, and approval badges (G1 for plans; G2 and G3 for code).
- Compare: two version pickers (default: the one before the latest → the latest). Added lines green with `+`, removed red with `−`, unchanged lines collapsed to a few lines of context with "show N unchanged lines". "These versions are identical" when so. One block per code file, only changed files open by default.
- Restore: on an older version, "Restore as new version" asks for confirmation stating that the new version must be approved (and, for code, checked) again. Afterwards the panel shows the new latest version; a 409 reloads and says the artifact changed.
- Usage panel: session average with call count, then one line per page (address, average, count), reused calls counted separately.
- Plain CSS, readable in the side column; generated types only (`npm run gen:types`, then remove the stray typegen line if it appears).

**Never:** Add backend behaviour; component libraries; hand-edit generated types.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Compare plan versions | plan v1, v2 | changed lines marked | N/A |
| Restore code | older version | confirm → new latest shown, not approved | N/A |
| Stale restore | other tab restored first | message, history reloaded | 409 shown |
| One version only | | no compare or restore controls | N/A |

**Decided by the tester:** a "History" button in the Test plan panel and in the Code panel opens that artifact's history in place, next to the version picker. Differences are shown in one column, added lines green with `+` and removed lines red with `−` (unified view).

</frozen-after-approval>

## Code Map

- `frontend/src/features/test_design/TestPlanPanel.tsx`, `useTestPlanEditing.ts` -- version picker (`setViewedVersion`); refresh after a restore.
- `frontend/src/features/codegen/CodePanel.tsx`, `useCode.ts` -- version picker and `reload()` (8.6).
- `frontend/src/features/usage/UsagePanel.tsx`, `usageFormat.ts` -- add averages.
- `frontend/src/api/client.ts` (`apiPost` with If-Match), `api/types.ts`, new `api/versions.ts`; new `features/versions/`.
- `frontend/src/index.css` -- plain CSS.

## Tasks & Acceptance

**Execution:**
- [x] `frontend/src/api/{versions,types}.ts`, generated schema.
- [x] `frontend/src/features/versions/` -- history list, diff view, restore.
- [x] `frontend/src/features/{test_design,codegen,usage}/` -- mount and averages.
- [x] `frontend/src/features/versions/*.test.tsx` -- matrix rows.

**Acceptance Criteria:**
- Given a restore, then the plan or code panel shows the new version as latest and its approve controls are enabled again.

## Implementation Notes

- Verified 2026-12-15 on macOS: vitest 19 files 123 passed; lint clean; tsc -b exit 0; `gen:types` left `tools/typegen` package files unchanged. Real containers (`-p tptv`, data copy, torn down with `down -v`): plan v1→v2 and code v1→v2 (repair) compared in the UI, code diff shows exactly the 7 locator/URL lines; restore of code v1 → v3 unapproved with no check results (Approve G2 disabled until checks pass), restore equal to latest writes nothing, plan v1 restored as v3. Fix during verification: the version list's "from" line now shows only plan, code and repair refs (scanned pages left out).

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- `cd frontend && npx vitest run && npm run lint && npx tsc -b` -- expected: all pass.

**Manual checks (if no CLI):**
- Real containers on a data copy: compare and restore a plan and a code version in the browser.
