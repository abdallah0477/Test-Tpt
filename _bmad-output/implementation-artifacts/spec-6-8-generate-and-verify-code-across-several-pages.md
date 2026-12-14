---
title: 'Story 6.8: Generate and verify code across several pages'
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

**Problem:** A multi-page plan can be approved (6.7) but generating code from it is refused.

**Approach:** Render one page class per Inspection, validate every member against its own page, and live-verify page by page, by address or on the page the tester reached by hand, into one record that G2 reads.

## Boundaries & Constraints

**Always:**
- One page class and module per Inspection, with names unique across the code (same or similar addresses get a suffix); member names are unique across all pages. Only the start page is `open()`ed; later pages are reached by the approved steps. The test file is named after the start page.
- Everything about a Finding is keyed by (inspection, finding): members, locator choice, warnings, swaps.
- Static validation checks each member against its own Inspection and allows exactly the generated page modules.
- "Verify on page" loads each page's address in turn and counts that page's members; it never clicks, types or submits. It needs G0 for every page's origin.
- "Verify current page", chosen for one page, counts that page's members on the newest tab as it is. If the shown address (ignoring query and fragment) isn't that page's, or its origin is unapproved, the page fails with the reason.
- Each live record carries every page's latest result for the same content hash. It passes only when all pages have been checked and every member matched exactly one. A page not yet checked keeps it failed.
- G2 is unchanged: latest static and latest live record passed for that version and hash.
- One-page code renders byte-identically, and stored code, records, hashes and approvals stay valid.

**Never:** navigate by clicking on the tester's behalf; change plans or checks; run tests (Epic 7).

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|---|---|---|---|
| Two-page generate | approved plan | two page classes, one test file | N/A |
| Same address twice | two states of one URL | distinct class and module names | N/A |
| All pages loadable | Verify on page | each page counted; passed | N/A |
| State-only page | loading gives other content | that page failed; others kept | hint: Verify current page |
| Then verify by hand | on the page, Verify current page | page passes; record passes; G2 allowed | N/A |
| Wrong page shown | address differs | page failed, both addresses | recorded |
| Swap on page 2 | pick another candidate | new version, only that member changes, checks "not run" | N/A |
| One-page code | stored before 6.8 | same files, approval holds | N/A |

</frozen-after-approval>

## Code Map

- `contracts/src/contracts/models.py` -- `PageObject` 551 add optional `inspection_id` and `TestCodeContent` 565 drop `max_length=1` (573), relax 589-592; `ValidationRecord` 616 add per-page results. New fields omitted at default (as `Member.swapped`, 541).
- `contracts/src/contracts/runner_api.py` -- `VerifyLocatorsRequest` 58: current-page mode, as `InspectRequest` 25-33.
- `backend/app/utils/code_render.py` -- `render_code` 195 uses `page_objects[0]`; one instance per class in 150-187.
- `backend/app/utils/runner_client.py` -- `verify_locators` gates on a URL; current-page path follows `inspect_current` (check reported origin before recording, as `inspection/jobs.py` 231-242).
- `backend/app/v1/codegen/build.py` -- `page_names` 114 can collide; `_targets` 136 and `names` 179 key by finding id alone; `warnings` 222. `swapped` 162 is already safe.
- `backend/app/v1/codegen/routes.py` -- remove 409 at 145-151; single Inspection at 97, 160, 185, 265, 313, 332; swap uses `page_objects[0]` 230 (load-all pattern: `test_design/routes.py` `_plan_inspections`).
- `backend/app/v1/codegen/{validate,verify,schemas}.py` -- `run_checks` 221, `check_locators` 191; verify `start` 186, `_members` 111, `_count_problems` 82, line 168; `latest_record` 249 reads the last line, hence cumulative records; `VerifyCodeRequest` 71 needs the page selector.
- `runner/app/` -- `verify_page.py` 54 `goto` optional; `worker.py` `_verify_job` 360 uses `pages[0]`; current mode reads `pages[-1]` as `_current_page` 268; `api.py` 101.
- `frontend/src/features/codegen/` -- `CodePanel.tsx` remove the multi-page block (28, 79-92), per-page check list with "Verify current page"; `MembersTable.tsx` 45 candidates and links from every page; `useCode.ts` 125, `api/codegen.ts` 36.
- `backend/tests/test_multi_page.py` 258 asserts the old refusal. `ARCHITECTURE-SPINE.md` AD-12.

## Tasks & Acceptance

**Execution:**
- [x] `contracts/`, `backend/app/utils/` -- shapes and rendering.
- [x] `runner/` -- current-page verify; real-browser tests.
- [x] `backend/app/v1/codegen/` -- build, validate, verify, swap; pytest for each matrix row.
- [x] `frontend/` -- page checks and members across pages; regenerate types; Vitest.
- [x] `ARCHITECTURE-SPINE.md`, `runner/README.md` -- record the change.

**Acceptance Criteria:**
- Given an approved two-page plan, when the tester generates, validates, verifies and approves, then no step needs a tool outside the UI.
- Given data stored before this story, when loaded, then hashes and approvals are unchanged.

## Implementation Notes

- `VerifyCodeRequest.current_page_of` (an inspection id) selects "Verify current page"; null loads every page.
- A live record keeps per-page results in `pages`; unchecked pages are `not_checked` problems. A new result, pass or fail, replaces that page's earlier one.
- A page that no case targets still gets a class (no members) and is checked; the test file doesn't import it.
- Page imports in the test file are in Ruff's sorted order (the static check enforces it).
- Verified in Linux Docker: backend 381 passed / 2 skipped, ruff clean; runner 51 passed; frontend 97 passed, lint and tsc clean. A two-page run with the real backend, Runner and Chromium on a copy of `data/` reached G2, and the rendered test passed. The model draft step and the clicks in the UI were not exercised that way.

- Independent re-run: backend and contracts 381 passed, 2 skipped, ruff clean; runner 51 passed, ruff clean; frontend 97 passed, lint and `tsc -b` clean; diff reviewed. The tester's manual UI test passed; no code-review stage, at the tester's request.

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- backend and contracts in Linux Docker: `uv run pytest -q`, `uv run ruff check . ../contracts`
- `runner`: `uv run pytest -q`
- `frontend`: `npm test`, `npm run lint`, `npx tsc -b`

**Manual checks:**
- On a copy of `data/`: two-page plan to G2.
