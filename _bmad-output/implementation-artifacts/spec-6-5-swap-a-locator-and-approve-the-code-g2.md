---
title: 'Story 6.5: Swap a locator and approve the code (G2)'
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

**Problem:** A tester can't change which observed locator a member uses, and nothing records that they reviewed one exact code version, so G2 (required before execution) doesn't exist.

**Approach:** A locator swap that writes a new code version with the same cases, swaps that survive regeneration, and `approve` which records G2 only when that exact version's latest static and live checks both passed.

## Boundaries & Constraints

**Always:**
- `PUT /api/v1/codegen/code/{code_id}/members/{member} {strategy, args}`, header `If-Match: <version>` (428 missing, 400 malformed, as test_design). Only on the latest version. The new `(strategy, args)` must be a stored candidate of that member's Finding in the source Inspection; any candidate, unique or not (6.3 then fails a non-unique one).
- A swap changes only that member's locator and marks it `swapped`; `cases` stay canonical-JSON identical (AD-17); `derived_from` = [previous code version, its test_plan version, inspection]; `created_by "tester"`. The new version is **not** auto-validated or approved.
- `Member.swapped: bool = False`, omitted from stored JSON when false, so existing versions and their hashes don't change.
- Regeneration (`POST /code`) keeps the latest version's swapped members: matched by the same FindingRef (same Inspection and finding_id), whatever the new member name. Others are chosen as before.
- `POST /code/{code_id}/approve {version, content_sha256}` records `gates.record(G2, session, target=test_code vN, content_sha256)` and returns the Approval. Required: latest version, matching hash, and the **latest** `static` and `live` records of that version both `passed` with that same `content_sha256`. Re-approving is allowed.
- Code responses carry `approved: bool` (a G2 Approval for exactly this code_id, version and hash), read through `utils/gates`.
- Swap and generation share the existing lock, and writes use `expected_version`.

**Never:** change steps or checks; change `gates.require` entries (`execution.run` stays a stub); call the model or Runner; auto-run validate/verify after a swap; touch `frontend/` (6.6).

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Swap | If-Match = latest, another candidate | 200, v+1, only that locator differs, `swapped`, no validation record | N/A |
| Same locator | candidate already in use | 200, `changed: false`, nothing written | N/A |
| Not a candidate | args not among the Finding's candidates | nothing written | 422 `not_a_candidate` |
| Unknown member / code | — | — | 404 `member_not_found` / `test_code_not_found` |
| Stale | If-Match older than latest | nothing written | 409 `version_conflict` + `latest_version` |
| Regenerate | newer G1 plan, Finding still targeted / no longer targeted | swap kept / gone | N/A |
| Approve | latest static + live passed | 200 G2 Approval; `approved true` | N/A |
| Not checked | a record missing or its latest one failed | refused | 409 `not_validated`, `details.missing`: `["static","live"]` subset |
| Old version / wrong hash | — | refused | 409 `version_conflict` / `content_mismatch` |
| After swap | approved vN, then swap | vN+1 `approved false`; vN stays approved | N/A |

</frozen-after-approval>

## Code Map

- `contracts/src/contracts/models.py` -- `Member.swapped` with a serializer that drops it when false; test that a 6.1-shaped member dumps unchanged.
- `backend/app/v1/codegen/build.py` -- `build(..., previous: TestCodeContent | None = None)` keeps swapped locators; `warnings()` unchanged.
- `backend/app/v1/codegen/routes.py` -- pass the latest content into `build` **inside** `_generate_lock` (the unchanged-hash comparison must use the built-with-swaps content); add `PUT .../members/{member}` and `POST .../approve`; `_version()` sets `approved`. Reuse `_envelope()`, `_inspection()`.
- `backend/app/v1/codegen/schemas.py` -- `SwapLocatorRequest {strategy, args}`, `ApproveCodeRequest {version, content_sha256}`, `TestCodeVersion.approved`.
- `backend/app/v1/codegen/validate.py` -- reuse `latest_record(code_id, version, kind)`.
- `backend/app/utils/gates.py` -- reuse `record`/`approvals`; no change needed. `test_design/routes.py` `_parse_if_match` / `approve_plan` are the patterns (copy, don't import across features, AD-1).
- Tests: `backend/tests/test_codegen_review.py` (new), reusing `codegen_samples.py`; write live records as in `test_codegen_verify.py`.

## Tasks & Acceptance

**Execution:**
- [x] contracts -- `swapped` + tests.
- [x] `build.py`, `routes.py`, `schemas.py` -- swap, keep-on-regenerate, approve, `approved`.
- [x] `backend/tests/test_codegen_review.py` -- every I/O row; `cases` canonical-JSON identical after a swap.

**Acceptance Criteria:**
- Given an approved version, when `gates.require("execution.run", ...)` is called, then it still raises `GateNotImplementedError`.

## Verification

**Commands:**
- backend, in Linux: `uv run pytest -q` -- all pass; `uv run ruff check . ../contracts` -- clean; `ruff format --check` on touched files.

## Implementation Notes

- Implemented by a dispatched subagent from this spec only; verified against a snapshot (`git stash create` → `9e2d159e7d0ef1cda23c54176c4684bf03036c9a`) plus copies of the untracked files. Changed: `contracts/src/contracts/models.py` (`Member.swapped`), `contracts/tests/test_contracts.py`, `backend/app/v1/codegen/{build,routes,schemas}.py`, new `backend/tests/test_codegen_review.py`.
- Verification: backend + contracts in Linux — 346 passed, 2 skipped (pre-existing `RUN_OLLAMA_TESTS`); `ruff check` and format clean. Every I/O row has a passing test.
- End to end (separate compose project, real Runner, copy of `data/`, plan `tp_01M9REFJ…` v5): stale swap → 409; swap `username_input` role→label → v2 `swapped`, unapproved; approve before checks → 409 `not_validated` [static, live]; validate + verify passed; approve → G2, `approved true`; regenerate same plan → v2 `changed false`, swap kept.
- Behaviour noted, per spec: a swap cannot be removed (swapping back keeps it `swapped`); swaps carry only from the latest code version; approval trusts the latest live record regardless of age; code from an older approved plan version stays approvable.
