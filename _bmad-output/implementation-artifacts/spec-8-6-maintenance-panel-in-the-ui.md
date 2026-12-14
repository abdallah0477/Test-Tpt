---
title: 'Maintenance panel in the UI'
type: 'feature'
created: '2026-12-14'
status: 'done'
baseline_commit: 'NO_VCS'
route: 'dispatch'
review_loop_iteration: 0
context: ['{project-root}/_bmad-output/implementation-artifacts/epic-8-context.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Rescanning, reviewing and repairing only exist as API calls.

**Approach:** A Maintenance section under the code panel that walks through rescan, review, answer and approve, then hands over to the existing checks and Run panel.

## Boundaries & Constraints

**Always:**
- Rescan: one address field for the start page (prefilled with the current one), "Rescan start page"; for each further page, "Rescan the page in the browser now" after the tester gets there by hand in the live view; "Compare" once every page has a rescan. Progress and failures shown. A rescan must not switch the workspace away from the plan and code being repaired.
- Members grouped `missing`, `ambiguous`, `changed`, `unchanged`, with new elements listed separately. Each flagged one shows old and new side by side with crops, differences, score, explanation and usage badge, and affected tests.
- Ambiguity questions: candidates side by side, one choice or "None of these", or skip. Nothing preselected.
- "Approve repair (G5)" states what will change and which tests stay affected; after it, a link to the new code version, with its existing check, verify and Run controls. Unrepaired members and flagged cases are visible there too.
- A repair survives a page reload (load the latest for this code). Plain CSS, readable in the side column (stack side-by-side content when narrow).

**Never:** Add backend behaviour; component libraries; hand-edit generated types.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Full demo flow | modified address | groups, question, approve, new version shown | N/A |
| Unreachable address | | message, earlier repair stays | shown inline |
| Code changed since compare | approve | "compare again" message | 409 shown |
| Explanation unavailable | | evidence shown with a note | N/A |

</frozen-after-approval>

## Code Map

- `frontend/src/features/codegen/CodePanel.tsx` -- mounts `RunPanel`; mount the new panel beside it. `useCode.ts` for queries; invalidate the code query after apply.
- `frontend/src/features/inspection/useInspectionFlow` -- `onDone` opens the new Inspection, which hides the plan and code; start rescans with the API (`api/inspection.ts`) and `useJobEvents` without opening them.
- `frontend/src/features/test_design/TestPlanPanel.tsx` -- builds Finding links from the plan's pages only; members of a repaired version must resolve against the code's pages.
- `frontend/src/features/execution/CaseResult.tsx` -- `AssistantProgress`, `UsageBadge`. `inspectionUrls.screenshot/crop`, `api/client.ts`, `api/types.ts`, `index.css`, `src/test/`.
- `frontend/tools/typegen` -- after `npm run gen:types`, remove the stray `frontend: file:../..` line from its `package.json` and lock.

## Tasks & Acceptance

**Execution:**
- [x] `frontend/src/api/{maintenance,types}.ts`, generated schema -- client.
- [x] `frontend/src/features/maintenance/` -- panel, hooks, views.
- [x] `frontend/src/features/codegen/`, `test_design/` -- mount; resolve repaired members; show broken marks.
- [x] `frontend/src/features/maintenance/*.test.tsx` -- matrix rows.

**Acceptance Criteria:**
- Given an applied repair, then the members table shows and can swap locators of repaired members.

## Implementation Notes

- Types regenerated from the backend's OpenAPI (served at the default URL); no stray `frontend: file:../..` line appeared in `tools/typegen` (macOS). The regeneration made `Member.broken` required and added the `repair_explanation` mode, so `MODE_LABEL` and two codegen test fixtures were updated. The two `AnswerRequest` schemas are now prefixed in the schema; the maintenance one is aliased via its route (`RepairAnswerRequest`).
- `features/maintenance/`: `MaintenancePanel` (rescan steps, groups, new elements, still-affected list, G5 approve, applied view), `RepairMemberCard` (old/new side by side, crops, differences, score, explanation + `UsageBadge`, question with radios, "Not the same element"/"Use this match" for changed members), `useMaintenance` (`useRescan`, `useRepair`), `repairText`.
- Mounted in `CodePanel` between the Code section and `RunPanel`, keyed by the latest code version; it always works on the latest version. After apply `useCode.reload()` re-reads the code and follows the new version; "Open code version N" selects it and scrolls to the Code panel.
- Rescans use `startInspection` / `inspectCurrentPage` + `useJobEvents` directly and never call `flow.open`. `useCurrentInspection` no longer refetches on window focus, so a rescan can't replace the shown Inspection when the tester comes back from the live view. A rescan that isn't `complete` is a message; nothing is compared.
- Repaired members resolve through `features/assistant/useLinkedPages`, which adds the code's own pages (and a repair's rescans) to the FindingLinks context; it is applied in `CodePanel` (so `TestPlanPanel` itself is unchanged) and in the Maintenance panel. `MembersTable` shows `broken`/`repaired` badges and disables swapping a broken member.
- Explanations start automatically after a compare when a flagged member has none; "Explain changes" asks again for missing or unavailable ones. Approve is disabled while an ambiguous member is unanswered (not skipped); 409s (`code_changed`, `content_mismatch`, `version_conflict`) are shown inline.
- Not done: after a full page reload the app still shows the session's latest Inspection, which may be a rescan; the tester opens the plan's page from the history and the panel then loads the code's latest repair.

- Verified 2026-12-14: vitest 116 passed (18 files), lint and `tsc -b` clean; `gen:types` on macOS left `frontend/tools/typegen/package.json` and its lock unchanged. Real containers (headless Chromium from the runner image): after a reload the session shows plan, code and the Maintenance panel with groups, the answered question, explanations with usage badges, affected tests, not-repaired list and the applied banner; "Rescan start page" rescanned in the real Runner without switching the workspace.

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- `cd frontend && npx vitest run && npm run lint && npx tsc -b` -- expected: all pass.

**Manual checks (if no CLI):**
- Real containers on a data copy: the demo flow in the browser.
