---
title: 'Story 7.1: Approve execution and run the code in the Runner (G3)'
type: 'feature'
created: '2026-12-14'
status: 'done'
route: 'dispatch'
review_loop_iteration: 0
context: ['{project-root}/_bmad-output/implementation-artifacts/epic-7-context.md']
baseline_commit: '0a31c8c'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Approved code (G2) can't be run: `execution.run` is a stub, so there is no execution approval, run or result.

**Approach:** The tester approves one exact code version (G3); the Runner runs it with pytest in its visible browser; the backend stores one run record with per-test status, screenshot, trace and failure details.

## Boundaries & Constraints

**Always:**
- `POST /api/v1/execution/approve {code_id, version, content_sha256}` records G3 only for the latest version with G2 and a matching hash.
- `POST /api/v1/execution/runs {code_id, version}` answers 403 unless that version's latest static and live records passed for its hash, G2 and G3 exist, and every origin it opens (page addresses and `goto` values) has G0.
- The rendered files and a manifest (file hashes, code hash, allowed origins, timeouts) go to `tests/{run_id}/` and are never changed. The Runner refuses a mismatch.
- Tests run in subprocesses with a Runner-owned conftest: fresh context per test matching the inspection settings, headed, the origin allowlist, minimal environment. A test whose page lands on an unapproved origin (e.g. by redirect) fails. The inspection browser and any manual login survive a run.
- Per-test limit is `execution.test_timeout_ms`; one hung or crashed test never loses the others' results. The run's limit grows with the number of tests.
- Each test has status `passed|failed|error|timeout`, duration, end screenshot and trace. A failure names the step or check in plain words, with message and stack. A killed test may lack screenshot and trace, and says so.
- A crashed, timed-out or restart-interrupted run is stored as failed with the reason. `run.json` is written once, after its blobs. Browser time is kept apart from model time.
- While a run is active, inspect and verify requests are refused (409 `run_in_progress`) instead of timing out in the queue.
- `GET` routes return a run, a code version's runs, and its blobs.

**Never:** add UI (the Run panel is 7.5; decided with the tester: no hand testing until 7.1-7.4 are reachable there); import or execute generated code in the backend; login reuse (7.2); feedback or revision (7.3); rerun approval (7.4): a second run of an already-run version is refused until then.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|---|---|---|---|
| Passing run | G2+G3 | all passed, screenshots, traces | N/A |
| Wrong expectation | check fails | failed, names the check | stored |
| Missing gate | no G3, or live not passed | no job | 403 with the reason |
| Old version / bad hash | approve v1 of 2 | nothing recorded | 409 |
| Hung test | exceeds limit | `timeout`; others run | stored |
| Tampered files | hash differs | nothing executed | failed run |
| Unapproved redirect | page lands off-origin | test fails | stored |
| Second run | already run | refused | 403 (G4 is 7.4) |

</frozen-after-approval>

## Code Map

- `backend/app/utils/gates.py` -- replace the `execution.run` stub (110-123); `record` 48 handles G3. Tests expecting the stub: `test_gates.py:55`, `test_codegen_review.py:223`.
- `backend/app/v1/codegen/validate.py` -- `latest_record` 259 must move to `utils` (AD-1: features don't import each other). Approve pattern: `codegen/routes.py` 277-308.
- `backend/app/utils/code_render.py` -- `render_code` 225; `_render_case` 197 should also yield line → step/check for the manifest; tests use `from pages.x import` so the job root goes on `sys.path`. Plain-word sentences exist only in `frontend/src/features/test_design/checkSentence.ts`.
- `backend/app/utils/{store,runner_client}.py` -- `write_once` 181, `runs/{run}/` owned by `v1/execution`; `_job_dir` accepts `run_`; add run/read calls; `finished_jobs` returns only `ins_` (238-243).
- `backend/app/v1/execution/` (new) -- follow `codegen/verify.py`; register and recover in `main.py` 38-52, 126-132; blob copy as `inspection/jobs.py` 185-228.
- `contracts/` -- `RunTestsRequest` (with timeouts), `RunResult` in `runner_api.py`; `run_` prefix exists.
- `runner/app/worker.py` -- add a `run` kind (139-148); keep calling `_pump` while waiting; subprocess output to a file. `api.py` reuse `_accept`. Guard and context settings 218-244.
- `runner/Dockerfile`, `docker-compose.yml` 50-71 -- read-only root, `/tmp` 512m, `pids_limit` 512, `mem_limit` 2g; pin `pytest`. Copy job files to `/tmp` and verify there; `--headed`, `--output` under `/tmp`, `-p no:cacheprovider`.

## Tasks & Acceptance

**Execution:**
- [x] `contracts/`, `backend/app/utils/` -- shapes, gate, client, line map.
- [x] `runner/` -- run job, conftest, watchdog; real-browser tests in the container, checking pids and memory.
- [x] `backend/app/v1/execution/` -- approve, run, read, recovery; pytest for each matrix row.
- [x] `ARCHITECTURE-SPINE.md`, `runner/README.md` -- record the change.

**Acceptance Criteria:**
- Given an approved, validated code version, when the tester approves G3 and runs it, then they can watch it in the live browser and the stored run survives a restart.

## Implementation Notes

- Runner: `app/run_tests.py` (one pytest subprocess per test) and `app/job_conftest.py`, copied into each job as `conftest.py`. `GET /runs/{job_id}` lets the backend tell a lost run from a slow one.
- Backend: `v1/execution`; `runs/{run}/request.json` marks an accepted run so a restart can recover it. A Runner that can't take the job stores nothing (503), so the version can still be run.
- Validation record reads moved to `utils/validation.py`; the one-run-at-a-time flag is `utils/run_state.py`.
- Manual check on a copy of `data/`: the two-page version ran and both tests failed for a real reason (the plan logs in as `JohnDoe`); the one-page version passed with a backend restart during the run.
- Open: `docker compose build runner` failed on PyPI download errors here; the container checks used the previous image with the new code copied in (same package versions).

- Independent re-run: backend and contracts 407 passed, 2 skipped, ruff clean; runner 59 passed, ruff clean; frontend 97 passed, lint and `tsc -b` clean; `docker compose build runner backend` succeeded on retry; diff reviewed. No code-review stage and no manual test until the end of the epic, at the tester's request.

## Spec Change Log

## Review Triage Log

## Design Notes

One pytest subprocess per test: no timeout plugin is installed, and a hang or crash then costs one test.

## Verification

**Commands:**
- backend and contracts in Linux Docker: `uv run pytest -q`, `uv run ruff check . ../contracts`
- `runner` in its image: `uv run pytest -q`
- `frontend` (regenerated types only): `npm test`, `npm run lint`, `npx tsc -b`

**Manual checks:**
- On a copy of `data/`: approve and run a two-page version in the real containers.
