---
title: 'Restore an earlier version'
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

**Problem:** The tester can only move forward; going back to an earlier plan or code means rebuilding it by hand.

**Approach:** `POST /api/v1/versions/{kind}/{id}/restore {version}` copies an earlier version's content into a new latest version marked `restored_from`, so history is never lost and every gate applies again.

## Boundaries & Constraints

**Always:**
- `If-Match: <latest version number>` is required (428 missing, 400 invalid, 409 `version_conflict` with `latest_version` when stale) through `utils/versioning.parse_if_match` / `version_conflict`.
- The new version is written with `store.append_version(..., restored_from=n, expected_version=latest, created_by="tester")`, `derived_from` = the restored version plus that version's own `derived_from` refs of other kinds (plan, Inspections), and the same `session_id`.
- It has no approvals and, for code, no validation records (both are keyed by version number), so G1 / G2 / G3 and static and live checks must all be done again. Restore never records an approval, never validates, never runs.
- Content equal to the latest version's: 200 with the latest version, nothing written (`changed: false`).
- Response: the new version's list entry (same shape as 9.1's list item) plus `changed`.

**Never:** Edit or delete a stored version; restore a repair; change a plan when code is restored or the other way round.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Restore plan v1 | plan at v3, If-Match 3 | 201, v4 = v1's content, `restored_from: 1`, not approved | N/A |
| Restore code v1 after a repair | code at v2 (maintenance) | 201, v3 = v1's content; validation empty; run refused until checks and G3 | N/A |
| Same as latest | restore v3 whose content equals latest | 200, `changed: false`, nothing written | N/A |
| Stale If-Match | two tabs | nothing written | 409 `version_conflict` |
| Unknown version / kind / id | | nothing written | 404 |

**Decided by the tester:** restoring code made from an older plan version is allowed; the response and the UI note "made from plan version N; the latest plan is version M" (`plan_version` and `latest_plan_version` in the response). All gates still apply again.

</frozen-after-approval>

## Code Map

- `backend/app/v1/versions/` (9.1) -- add the route and request schema here.
- `backend/app/utils/store.py:append_version` -- `restored_from`, `expected_version`; raises `ConflictError`.
- `backend/app/utils/versioning.py` -- shared If-Match helpers (from 8.4).
- `backend/app/utils/gates.py:approved_version`, `backend/app/utils/validation.py:latest_record` -- keyed by version: prove the restored version starts empty.
- `backend/app/v1/codegen/routes.py` -- `_generate_lock` is private to codegen; rely on `expected_version` instead.

## Tasks & Acceptance

**Execution:**
- [x] `backend/app/v1/versions/{routes,schemas}.py` -- restore route.
- [x] `backend/tests/test_versions.py` -- matrix rows; after restoring code, `gates.require("execution.run")` refuses until validation, verify and G3 are done again.

**Acceptance Criteria:**
- Given a restored version, then the diff between it and the version it restored reports `identical: true`.
- Given a restore, then every earlier version file is byte-identical before and after.

## Implementation Notes

- Check order: kind/id (404) -> If-Match (428/400) -> stale against the latest (409) -> restored version (404) -> same content (200, nothing written) -> `append_version(expected_version=...)`, whose `ConflictError` also maps to 409 `version_conflict` with `latest_version`.
- `session_id` of the new version is the latest version's (the artifact's session).
- `RestoreResult` extends 9.1's `VersionInfo` with `changed`, `plan_version`, `latest_plan_version` (both null for a plan).
- `frontend/src/api/schema.d.ts` was not regenerated (9.1 did not either); left for 9.4, which adds the UI.

- Verified 2026-12-14 on macOS: backend 522 passed, 2 skipped; ruff clean; all matrix rows covered in `tests/test_versions.py`.

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- `cd backend && uv run pytest -q && uv run ruff check . ../contracts` -- expected: all pass.
