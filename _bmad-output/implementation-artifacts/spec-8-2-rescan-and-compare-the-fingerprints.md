---
title: 'Rescan and compare the fingerprints'
type: 'feature'
created: '2026-12-14'
status: 'done'
route: 'dispatch'
review_loop_iteration: 0
baseline_commit: 'c89aaef7ab90b50925cef392109631ea91d62208'
context: ['{project-root}/_bmad-output/implementation-artifacts/epic-8-context.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** When a page changes, the tester can't tell which members of their generated code still point at the right element or which tests are affected.

**Approach:** A new `v1/maintenance` feature compares the Inspections the code was built from with new Inspections of the changed pages, using one code-only scoring function, and stores the result as version 1 of a repair.

## Boundaries & Constraints

**Always:**
- `POST /api/v1/maintenance/rescans {code_id, version, pages: [{source_inspection_id, inspection_id}]}` returns 201 with the repair. `GET /api/v1/maintenance/repairs/{rep_id}` returns the latest (or `?version=`), `GET /api/v1/maintenance/repairs?code_id=` lists them.
- The new Inspections are made the usual way (6.7/6.8) before this call; a new origin gets G0 there. One for every page of the code, all of the same Session and `complete`. Stored Inspections are never changed. No model is called.
- One function scores two fingerprints, 0 to 1. Candidates for an old element are new Findings on the matching page with the same role (same tag and type when it has no role). Compared fields: accessible name and label by text similarity; id, data_testid, name, type and container by equality; only fields present on either side count. Suggested weights: name .25, id .2, label .15, data_testid .15, name attribute .1, container .1, type .05.
- Status per member, with `[matching] margin` and `threshold` (AD-11): no candidate → `missing`; best below threshold, or top two within the margin, or two members claim the same new element, or the best has no unique locator → `ambiguous`; otherwise `unchanged` when the member's current (strategy, args) is a unique candidate of the best match, else `changed` with that element's best unique locator.
- The repair records, per member: page, status, old FindingRef and locator, candidates (FindingRef, score, per-field old/new differences, unique locator or none) ordered by score, the chosen one (set only for `unchanged` and `changed`), and affected `tc_id`s. Also: new elements no member matched or considered, and flags for cases whose `goto` or `url_contains` value refers to an old page address that moved.
- Stored under `artifacts/repair/{rep_id}/` with `store.append_version`, owned by `v1/maintenance`. Comparing the same code version again appends to the same repair.

**Never:** Change test code or plans; import other `v1` features or `playwright`; let anything but the scoring function order candidates; tune rules to the demo site's names.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Demo pages | code from original, rescans of modified | button and sign-out link `changed`; "Remember me" `ambiguous` with both new boxes; forgot link `missing`; username, password `unchanged` | N/A |
| Same pages | rescans identical to the sources | all `unchanged`, no flags | N/A |
| Page left out or unknown source id | `pages` doesn't cover the code | nothing stored | 422 `pages_mismatch` |
| Other Session, not `complete` | bad Inspection | nothing stored | 422 `bad_rescan` |
| Unknown code or version | | | 404 |

</frozen-after-approval>

## Code Map

- `contracts/src/contracts/models.py` -- `TestCodeContent` (`inspection_id_of`, `Member.finding`), `Fingerprint`, `Finding.locators`; add `RepairContent` and its parts here and export. `rep` id prefix exists in `ids.py`.
- `backend/app/utils/store.py` -- `append_version("repair", ...)`, `read_version`, `list_dir`.
- `backend/app/utils/context.py` -- `session_inspection` checks ownership.
- `backend/app/v1/codegen/build.py:best_candidate` -- the unique-locator rule; move it to `utils/` rather than importing across features.
- `backend/app/v1/codegen/routes.py` -- route, error and hash patterns. `backend/app/main.py` -- register the router.
- `demo-site/` -- the two versions; `config.toml [matching]`, `utils/config.py`.

## Tasks & Acceptance

**Execution:**
- [x] `contracts/src/contracts/models.py`, `__init__.py` -- repair models.
- [x] `backend/app/v1/maintenance/{matching,compare,routes,schemas}.py`, `backend/app/main.py` -- scoring, statuses, routes.
- [x] `backend/tests/test_maintenance.py` -- every matrix row; the demo row with Findings shaped like the demo pages' real extraction; margin and threshold edges.

**Acceptance Criteria:**
- Given a two-page code version, when compared, then members are matched only against their own page's new Inspection.
- Given a repair, then `affected` of each member lists exactly the cases that use it.

## Implementation Notes

- `best_candidate` moved to `backend/app/utils/locator_choice.py`; codegen imports it from there.
- A margin of exactly `[matching] margin` counts as "within"; a score of exactly `threshold` passes. Scores are rounded to 4 decimals.
- A member claims its best match only when that match reaches the threshold and is clear of the margin.
- Flags: `goto` when its value is a moved page's old address; `url_contains` when the value is in the old address and no longer in the new one.
- `new_elements` are all elements of the new pages that are in no member's candidate list.
- `gen:types` was not run; Story 8.6 regenerates the frontend types.

- Independent check: backend 462 passed, 2 skipped, contracts 38 passed, ruff clean; real containers on a data copy with a two-page demo plan gave the expected statuses (button and log-out `changed`, "Remember me" `ambiguous`, forgot link `missing`, fields `unchanged`).
- Known limit of the suggested weights: an element with few attributes can reach the threshold on a weak name match (a "Help" link replaced by "Home" scores about 0.64).

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- Backend and contracts tests plus `ruff check` in a Linux Docker container (tests fail natively on Windows) -- expected: all pass.
