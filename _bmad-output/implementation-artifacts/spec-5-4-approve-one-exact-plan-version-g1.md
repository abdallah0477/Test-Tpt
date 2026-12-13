---
title: 'Story 5.4: Approve one exact plan version (G1)'
type: 'feature'
created: '2026-12-13'
status: 'done'
route: 'dispatch'
review_loop_iteration: 0
context: []
baseline_commit: '220259b2a163907baf22a03301a0ba74812ee665'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Nothing records that a tester approved a specific test plan version, so `gates.require("codegen.generate")` fails closed unconditionally (`_phase2` stub) and code could otherwise be generated from an unapproved or stale plan.

**Approach:** Add `POST /api/v1/test_design/plans/{tp_id}/approve {version, content_sha256}` that records a G1 `Approval` via `gates.record` after checking the version is current, the hash matches, and no precondition/expected result is still `assumption` (reuse `plan.open_assumptions`). Replace the `codegen.generate` entry in `gates.REQUIREMENTS` with a real check: a G1 `Approval` exists whose `target` is exactly `{kind: "test_plan", id: tp_id, version}`.

## Boundaries & Constraints

**Always:**
- Only the plan's current latest version may be approved (`version` must equal `stored.version`).
- `content_sha256` must equal the stored version's actual `content_sha256`.
- Approving while any `open_assumptions(content)` entry exists is refused; the response lists the open `{tc_id, path}` pairs.
- Approving the same version twice is allowed (idempotent: both calls record a G1 `Approval` line; `gates.require` only needs at least one to match).
- `gates.require("codegen.generate", session_id, tp_id, version)` passes iff some G1 `Approval` for that session has `target == VersionRef(kind="test_plan", id=tp_id, version=version)`.

**Never:**
- Do not touch `execution.run`, `execution.rerun`, `maintenance.apply` — still `_phase2` stubs, out of scope.
- Do not build anything that calls `codegen.generate` (no codegen feature exists yet) — this story only makes the gate check itself real and testable.
- Do not add a GET /approvals listing endpoint — not requested.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Clean approve | vN, no assumptions, correct hash | 200, G1 `Approval` recorded and returned | N/A |
| Open assumption | vN has an `assumption` item | refused | 409 `assumptions_remain` + list of `{tc_id, path}` |
| Stale version | `version` != `stored.version` | refused | 409 `version_conflict` + `latest_version` |
| Hash mismatch | `content_sha256` != stored hash of that version | refused | 409 `content_mismatch` |
| Re-approve same version | vN already has a G1 approval | 200, another G1 `Approval` recorded (idempotent) | N/A |
| Gate check, approved | G1 approval exists for exact `{tp_id, version}` | `gates.require("codegen.generate", ...)` returns normally | N/A |
| Gate check, no/older approval | no G1, or G1 only for an earlier version | raises | `GateError` (not `GateNotImplementedError`) |

</frozen-after-approval>

## Code Map

- `backend/app/utils/gates.py` -- replace `REQUIREMENTS["codegen.generate"]` (currently `_phase2(...)`) with `_require_codegen_generate(session_id, tp_id, version)`; iterate `approvals(session_id)`, match `Gate.G1` + `VersionRef` equality.
- `backend/app/v1/test_design/routes.py` -- add `POST /plans/{tp_id}/approve`; follow `edit_plan`'s pattern for loading `stored = _version(tp_id)`; use `plan.open_assumptions(stored.content)` for the assumption check.
- `backend/app/v1/test_design/schemas.py` -- add `ApprovePlanRequest {version: int, content_sha256: str}`.
- `contracts` -- no change needed: `Approval`, `Gate`, `VersionRef` already exist and already round-trip as a route response elsewhere (`Approval` is already exported in `contracts/__init__.py`).
- `backend/tests/test_gates.py` -- `test_phase2_actions_fail_closed` currently parametrizes `codegen.generate` as still-phase2; drop it from that list and add dedicated tests for `_require_codegen_generate`.
- `backend/tests/test_test_design.py` -- add tests for the new `/approve` endpoint (reuse this file's existing fixtures/helpers for building a plan with a given basis mix, as Story 5.2/5.3's tests do).

## Tasks & Acceptance

**Execution:**
- [x] `backend/app/utils/gates.py` -- implement `_require_codegen_generate` and wire it into `REQUIREMENTS["codegen.generate"]` -- makes the gate real instead of a blanket stub
- [x] `backend/app/v1/test_design/schemas.py` -- add `ApprovePlanRequest` -- typed request body
- [x] `backend/app/v1/test_design/routes.py` -- add `approve_plan` route implementing the Boundaries & Constraints above, returning the `Approval` -- the only writer of G1 for test plans
- [x] `backend/tests/test_gates.py` -- update `test_phase2_actions_fail_closed` (remove `codegen.generate`); add tests covering the I/O matrix's two gate-check rows
- [x] `backend/tests/test_test_design.py` -- add tests covering the I/O matrix's five `/approve` rows

**Acceptance Criteria:**
- Given a plan version with no assumptions and a correct hash, when approved, then a G1 `Approval` is recorded with `target={kind: "test_plan", id: tp_id, version}` and returned.
- Given G1 approved on vN, when the plan is edited (vN+1 created), then `gates.require("codegen.generate", ses, tp_id, N+1)` still raises `GateError` (no approval exists for N+1).

## Implementation Notes

Implemented as specified: `_require_codegen_generate` in `gates.py` replaces the `codegen.generate`
`_phase2` stub, matching a stored G1 `Approval`'s `target` (`VersionRef`) by equality against
`{kind: "test_plan", id: tp_id, version}`. `approve_plan` in `routes.py` checks, in order,
stale version (409 `version_conflict`), hash mismatch (409 `content_mismatch`), then open
assumptions via the existing `plan.open_assumptions` (409 `assumptions_remain`, with the
`{tc_id, path}` list), before calling `gates.record(Gate.G1, ...)` and returning the `Approval`
directly as the response model. Re-approving the same version is intentionally allowed (no
"already approved" check) per the idempotency requirement — it just appends another G1 line.

Independently verified (not just the implementing subagent's own report): read the full diff of
every touched file (`gates.py`, `routes.py`, `schemas.py`, `test_gates.py`, `test_test_design.py`)
against this spec's Boundaries, I/O Matrix and Tasks — all match exactly, no scope creep (no
`execution.*`/`maintenance.*` changes, no new GET /approvals endpoint). Ran the full suite myself
via WSL Ubuntu (this project's tests can't run natively on Windows: `store._fsync_dir` uses a
POSIX-only `os.open(directory, os.O_RDONLY)` trick, a pre-existing, unrelated limitation):
`test_gates.py` + `test_test_design.py` → 72/72 passed; full backend suite → 202 passed, 2
skipped, 0 failed; `contracts` suite (via backend's venv) → 32/32 passed; `ruff check` on all five
touched files → clean. `git status`/`git clean -ndx` confirmed no stray leftover files. All five
Tasks and both Acceptance Criteria confirmed satisfied; every I/O Matrix row has a passing,
registered test covering it (`test_approve_clean_plan_records_and_returns_g1`,
`test_approve_refuses_open_assumptions`, `test_approve_refuses_stale_version`,
`test_approve_refuses_hash_mismatch`, `test_reapprove_same_version_is_idempotent_and_records_again`,
`test_gate_passes_after_approval_but_not_for_a_later_edited_version`,
`test_codegen_generate_passes_with_matching_g1_approval`,
`test_codegen_generate_raises_without_or_with_older_approval`).

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- `uv run pytest backend/tests/test_gates.py backend/tests/test_test_design.py -v` -- expected: all pass
- `uv run ruff check backend/app/utils/gates.py backend/app/v1/test_design/routes.py backend/app/v1/test_design/schemas.py backend/tests/test_gates.py backend/tests/test_test_design.py` -- expected: clean
