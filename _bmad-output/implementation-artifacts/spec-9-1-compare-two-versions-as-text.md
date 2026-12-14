---
title: 'Compare two versions as text'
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

**Problem:** Plans and code are versioned, but the tester cannot see what changed between two versions, so approving or restoring one is guesswork.

**Approach:** A new `v1/versions` feature lists an artifact's versions and returns a line diff, computed by code, between any two of them: canonical JSON for a plan, rendered `.py` files for code.

## Boundaries & Constraints

**Always:**
- Kinds are `test_plan` and `test_code` only (repairs are out of scope).
- `GET /api/v1/versions/{kind}/{id}` lists every version: number, `created_at`, `created_by`, `derived_from`, `restored_from`, `content_sha256`, and its approvals (gate and time) from `gates.approvals`. Plans and code versions written by maintenance (`created_by: maintenance`) are listed like any other.
- `GET /api/v1/versions/{kind}/{id}/diff?from=a&to=b` returns, per file, the lines with an op (`same`, `added`, `removed`) plus counts of added and removed lines. A plan is one file, `plan.json`: `content` as canonical JSON pretty-printed with 2-space indents and sorted keys. Code is the rendered files from `render_code(content)`; a file that exists in only one version is all added or all removed.
- Identical content says so (`identical: true`, no changed lines). `from` may be newer than `to`; the diff is always `from` → `to`.
- Read-only: nothing is written; no model is called.

**Never:** Import another `v1` feature; diff the stored `.py` files or anything but `content`; use a third-party diff library (use `difflib`).

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Plan edit | plan v1 → v2, one case reworded | `plan.json` with that line removed and added | N/A |
| Code repair | demo code v1 → v2 (8.5 repair) | only locator and URL lines differ in `pages/*.py`; test files `same` | N/A |
| Same version or same content | from = to, or equal hashes | `identical: true` | N/A |
| Unknown kind, id or version | | nothing | 404 `kind_not_found` / `artifact_not_found` / `version_not_found` |
| Missing `from` or `to` | | nothing | 422 |

</frozen-after-approval>

## Code Map

- `backend/app/utils/store.py` -- `read_version`, `list_versions`, `VERSION_KINDS`. Read-only here.
- `backend/app/utils/code_render.py` -- `render_code(content) -> {path: text}` for code files.
- `backend/app/utils/gates.py` -- `approvals(session_id)`; match `a.target == VersionRef(kind, id, version)` and the version's `content_sha256`.
- `contracts/src/contracts/ids.py` -- canonical JSON rules (sorted keys); pretty-print with `json.dumps(content, sort_keys=True, indent=2, ensure_ascii=False)`.
- `backend/app/main.py` -- register the new router.
- `backend/app/v1/maintenance/` -- example of a small feature package (`routes.py`, `schemas.py`).

## Tasks & Acceptance

**Execution:**
- [x] `backend/app/v1/versions/{__init__,routes,schemas,diff}.py` -- list and diff routes; `diff.py` is pure (`difflib.SequenceMatcher` per file, line ops).
- [x] `backend/app/main.py` -- include the router.
- [x] `backend/tests/test_versions.py` -- matrix rows, including a maintenance-written code version and a plan with approvals listed.

**Acceptance Criteria:**
- Given a plan with an approved v2, when listed, then v2 shows its G1 approval and v1 shows none.
- Given any two versions, then the diff contains every line of both sides exactly once in order (rebuilding each side from it gives the original text).

## Implementation Notes

- Verified 2026-12-14 on macOS: backend 516 passed, 2 skipped; ruff clean; all matrix rows covered by `tests/test_versions.py`.

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- `cd backend && uv run pytest -q && uv run ruff check . ../contracts` -- expected: all pass.
