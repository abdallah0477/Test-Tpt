---
title: 'Story 5.2: Edit test cases; every edit is a new version'
type: 'feature'
created: '2026-12-09'
status: 'done'
route: 'dispatch'
review_loop_iteration: 0
context: []
baseline_commit: '220259b2a163907baf22a03301a0ba74812ee665'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** A stored test plan (Story 5.1) is a one-shot draft the tester can't correct — no way to add, remove, reorder, or reword cases/steps/preconditions/expected results, or confirm an assistant assumption, before approving the plan.

**Approach:** Add `PUT /api/v1/test_design/plans/{tp_id}` that accepts the whole edited plan content, validates it with 5.1's existing target/action rules (widened to the full Inspection, not just Scope), recomputes `basis` itself, assigns stable `tc_id`s, and stores it as a new version with optimistic concurrency keyed on the version number.

## Boundaries & Constraints

**Always:**
- One write endpoint, whole-content replace (`{cases: [...]}`); add/remove/reorder/reword are all the same operation.
- `If-Match: <version>` is required and names the version the edit was based on; checked against the plan's true latest version under `store`'s per-path lock (new `expected_version` option on `append_version`), so two edits based on the same version can't both succeed.
- Missing `If-Match` → 428 `if_match_required`; non-numeric → 400 `invalid_if_match`; stale → 409 `version_conflict` with the latest version in `details`.
- `created_by="tester"` (fixed literal — single-tester project, no identity system).
- `inspection_id` and `goal` are always copied from vN's content, never taken from the client.
- `tc_id`: a case citing an id that exists in vN keeps it; an id not in vN → 422 (can't invent/revive ids); duplicate ids in one request → 422; a case with no id gets `tc_{max+1}`, where `max` is the highest case-id number used in **any** stored version of this plan (scan all versions), so a deleted id is never reused. Request order is the stored order.
- `basis`: the client may only claim `tester_confirmed` or `assumption`. `observed` is always code-computed via 5.1's `holds_now` rule; a client claim of `observed` that `holds_now()` disproves → 422 `basis observed is set by code only`. A check `holds_now()` proves true is stored `observed` even if the client sent something else.
- Target/action validation reuses 5.1's `action_problem` / `check_problem` / `holds_now` (`plan.py`), generalized to check against **all** of the Inspection's Findings, not just the Scope.
- Identical content (same `content_sha256` as vN) is a no-op: 200 with vN unchanged and `changed: false`; nothing is written.
- A failing edit → 422 `invalid_plan`, `details.problems: [{tc_id, path, message}]`; nothing is stored.

**Never:**
- No per-field PATCH endpoints — only the one whole-content PUT.
- No new `contracts/` types — edit-request schemas (`EditTestCase`, etc.) are backend-only, added to `v1/test_design/schemas.py`.
- No work on Story 5.3 (clarification), 5.4 (G1 approval), or 5.5 (UI) — out of scope here.
- No change to `store.update_json`/session `rev` semantics — this is a new, separate `expected_version` path on `append_version` only.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Happy-path edit | vN exists, `If-Match: N`, valid edited cases | 201→200 new vN+1, `created_by="tester"`, `derived_from` = [test_plan vN, inspection v1] | N/A |
| Stale If-Match | `If-Match: N` but latest is N+1 | nothing written | 409 `version_conflict`, `details.latest_version` |
| Missing If-Match | no header | nothing written | 428 `if_match_required` |
| Invalid If-Match | `If-Match: abc` | nothing written | 400 `invalid_if_match` |
| Concurrent edits, same base | two PUTs both `If-Match: N` | exactly one succeeds (vN+1) | the other gets 409 `version_conflict` |
| Bad target/action | step/check targets a Finding that can't do that action | nothing written | 422 `invalid_plan`, `{tc_id, path, message}` |
| Unknown tc_id | case cites a tc_id never used in this plan | nothing written | 422 `invalid_plan` |
| Duplicate tc_id | two cases share a tc_id in the request | nothing written | 422 `invalid_plan` |
| False `observed` claim | client sets `basis: observed` but `holds_now()` is false | nothing written | 422 `basis observed is set by code only` |
| Confirm an assumption | client sends `basis: tester_confirmed` + new wording, `holds_now()` false | stored as `tester_confirmed` with tester's text | N/A |
| Identical content | edited cases hash-equal to vN | 200, vN returned, `changed: false`, no write | N/A |
| New case, no tc_id | case has no `tc_id`; highest ever used (any version) is `tc_3` | new case stored as `tc_4` | N/A |

</frozen-after-approval>

## Code Map

- `backend/app/utils/store.py:228` `append_version(...)` — add `expected_version: int | None = None` kwarg; under the existing per-directory lock, before assigning `n`, compare to `(_version_numbers(directory) or [0])[-1]`; mismatch raises the existing `ConflictError`. 5.1's call site is unaffected (passes nothing).
- `backend/app/v1/test_design/schemas.py` — add `EditTestCase`/`EditPrecondition`/`EditExpected` request shapes (tc_id optional, basis restricted to tester_confirmed/assumption at the validation layer, not the schema). Reuse `contracts.TestStep` as-is for steps.
- `backend/app/v1/test_design/plan.py` — `action_problem`, `check_problem`, `holds_now` (lines ~84-141) already take `Finding` objects; add an edit-path validator that checks against `{f.finding_id: f for f in inspection.findings}` instead of `scope.in_scope()`. Add tc_id-scanning (`store.list_versions` + `store.read_version` per version) and the basis-recompute/reject-false-observed logic.
- `backend/app/v1/test_design/routes.py:48-66` `_version`, `_summary` — reuse to load vN and build the response. Add `PUT /plans/{tp_id}` following `v1/session/routes.py:59-66`'s `_parse_if_match` pattern (428/400), same `ApiError(status, code, message, details)` 4-arg shape (`backend/app/utils/errors.py:9-15`).
- `backend/tests/test_test_design.py` — existing fixtures `fake`, `client`, `ready_session`, `run_plan`, `case`, `answer` (full file already read); add edit-endpoint tests following `test_specific_version_and_missing_version`/`test_guards_and_not_found`'s style.
- `backend/app/main.py:130` — no change needed; new route joins the existing registered router.

## Tasks & Acceptance

**Execution:**
- [x] `backend/app/utils/store.py` -- add `expected_version` to `append_version` -- enables optimistic concurrency without touching `update_json`
- [x] `backend/app/v1/test_design/schemas.py` -- add edit-request models -- backend-only input shape, kept out of `contracts/`
- [x] `backend/app/v1/test_design/plan.py` -- generalize target/action validation to all Findings; add basis-recompute and tc_id-scan helpers -- reuses 5.1's rules instead of duplicating them
- [x] `backend/app/v1/test_design/routes.py` -- add `PUT /plans/{tp_id}` -- the story's one new endpoint
- [x] `backend/tests/test_test_design.py` -- add edit-path tests covering the I/O matrix -- pins the behavior down

**Acceptance Criteria:**
- Given a stored plan at vN, when `PUT .../plans/{tp_id}` is sent with `If-Match: N` and valid cases, then vN+1 is stored with `created_by: "tester"` and the correct `derived_from`, and vN is still readable at `?version=N`
- Given a stale, missing, or malformed `If-Match`, when the edit is sent, then nothing is written and the matching error (409/428/400) is returned
- Given an edit identical in content to vN, when sent, then no version is written and the response reports `changed: false`

## Implementation Notes

Implemented as specified:
- `store.append_version` gained `expected_version` (optimistic concurrency under the existing
  per-directory lock); 5.1's call site is unaffected.
- `schemas.py` gained `EditPrecondition`, `EditExpected`, `EditTestCase`, `EditPlanRequest`
  (backend-only) and `TestPlanEditResult` (`TestPlanVersion` + `changed: bool`).
- `plan.py` gained the edit-path validator: `max_case_number` (scans every stored version),
  `recomputed_basis` (observed is proof, never a claim), `build_edit_case` and `apply_edit`,
  reusing `action_problem`/`check_problem`/`holds_now` against all of the Inspection's Findings.
- `routes.py` gained `PUT /plans/{tp_id}` with the `_parse_if_match` 428/400 guard, the
  409 `version_conflict` paths (pre-check and the `store.ConflictError` from the actual write),
  the identical-content no-op (`changed: false`, nothing written), and `created_by="tester"`
  with `derived_from = [test_plan vN, inspection v1]`.
- `tests/test_test_design.py` gained 13 tests covering every row of the I/O matrix.

Verified locally: this Windows sandbox denies `os.open()` on a directory (used for the
fsync-after-rename in `store.py`), which makes most of `test_store.py` and `test_test_design.py`
fail with `PermissionError` even on an unmodified checkout -- a pre-existing environment
limitation, not something this story introduced. Verified by patching `store._fsync_dir` to a
no-op in-process (not committed) and running the full suite: all 46 tests in
`test_test_design.py` pass, and the rest of the backend suite passes except one
pre-existing/flaky thread-interleaving test unrelated to this change (confirmed to also fail
on the pre-change checkout). `ruff check` is clean on every touched file.

## Spec Change Log

## Review Triage Log
