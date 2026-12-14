---
title: 'Story 7.4: Approve a rerun (G4)'
type: 'feature'
created: '2026-12-14'
status: 'done'
route: 'dispatch'
review_loop_iteration: 0
baseline_commit: '0a31c8c'
context: ['{project-root}/_bmad-output/implementation-artifacts/epic-7-context.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** A code version can be run once, with no way to approve running it again, and only the latest version can be approved to run.

**Approach:** A G4 approval allows exactly one more run of the same code version, of all or chosen tests. Any code version with G2 can be approved to run or rerun.

## Boundaries & Constraints

**Always:**
- G3 (`/approve`) no longer requires the latest version: any version with G2, a matching hash and passing checks can be run (decided with the tester).
- `POST /api/v1/execution/approve-rerun {code_id, version, content_sha256}` records G4 for any such version, only when it has been run and has no unused G4.
- A second or later run needs `gates.require("execution.rerun")` and everything a first run needs (G3, passing checks, G0). One G4 allows one run; a run refused before it is stored does not use it up.
- A rerun may name `tc_ids`; default all. A first run is always all tests. `reuse_login` is chosen per run.
- Each run is stored separately; earlier results never change.

**Never:** UI (7.5); automatic reruns.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|---|---|---|---|
| Older version | v1 of 2, with G2 | G3, run and rerun work | no G2: 409 |
| Rerun all | run once, G4 | all tests run | N/A |
| Chosen test | G4, one tc_id | only it runs | N/A |
| No G4 | second run | no job | 403 |
| G4 used | third run | no job | 403 |
| Approve too early or twice | never run, or unused G4 | nothing recorded | 409 |
| Unknown or empty tc_ids, or a subset first run | request | no job; G4 kept | 422 |

</frozen-after-approval>

## Code Map

- `backend/app/v1/execution/routes.py` `approve_run` -- drop the latest-only check.
- `backend/app/utils/gates.py` -- stub `execution.rerun` ~163; `record` 57, `approved_version` 119. `Approval` has no case list.
- `backend/app/v1/execution/runs.py` -- second-run refusal ~247, `run_ids` 65: allow while G4 count >= existing runs. `_manifest` 79 and `request["cases"]` ~130 take the subset; `run_timeout_ms` follows it. `schemas.py` `StartRunRequest`.
- Runner needs no change: it runs `manifest.cases` only.
- Tests expecting the stub: `test_gates.py` ~55, `test_execution.py` ~372.

## Tasks & Acceptance

**Execution:**
- [x] `backend/` -- approve, gate, subset; pytest per matrix row.
- [x] Frontend types; `ARCHITECTURE-SPINE.md`.

**Acceptance Criteria:**
- Given a run version, when the tester approves a rerun of one test, then one new run holds only that test and the earlier run is unchanged.

## Implementation Notes

- `gates.unused_rerun` is the one G4 count, used by both `/approve-rerun` and the `execution.rerun` gate.
- Naming every test in `tc_ids` on a first run is accepted, since it is not a subset. Duplicates are ignored.
- Bad `tc_ids` answer 422 `invalid_tc_ids`; `/approve-rerun` answers 409 `not_run_yet` or `rerun_already_approved`.

- Independent check: backend and contracts 436 passed, 2 skipped, ruff clean; runner 65 passed; frontend 97 passed, lint and `tsc -b` clean; diff reviewed. Real containers on a copy of `data/`: older version approved and run, rerun refused without G4, one chosen test rerun on G4, third run refused, first run unchanged.

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- backend and contracts in Linux Docker: `uv run pytest -q`, `uv run ruff check . ../contracts`
- `frontend` (types only): `npm test`, `npm run lint`, `npx tsc -b`
