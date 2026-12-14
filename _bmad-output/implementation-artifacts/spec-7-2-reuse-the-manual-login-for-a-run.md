---
title: 'Story 7.2: Reuse the manual login for a run'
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

**Problem:** Each test starts in a fresh, signed-out browser, so a page behind a login can't be tested without giving the assistant credentials.

**Approach:** An opt-in per run copies the login the tester made by hand in the inspection browser into each test's fresh context, in memory only.

## Boundaries & Constraints

**Always:**
- `POST /api/v1/execution/runs` takes `reuse_login`, default false; without it behaviour is unchanged.
- With it, the Runner copies the Session inspection context's cookies and local storage, for approved origins only, once at the start of the run; every test gets the same copy, through the Runner's conftest.
- The copy stays in memory and passes to the test subprocess through an inherited pipe: never a file, environment variable, command argument, log, result, or any response to the backend.
- A run that reuses the login records no Playwright trace; screenshots and failure details stay. The run record stores `login_reused: true`, nothing of its contents, and each test notes why it has no trace.
- If the Session has no inspection browser, or it holds no cookie or local storage for the code's origins, the run is refused with "sign in by hand in the browser first" and nothing is stored, so the version's one run is not used up. If the login vanishes after acceptance, the run fails with that reason and no test runs signed out.
- The inspection context is only read; all 7.1 rules (gates, allowlist, limits) still apply.

**Never:** read, type or store credentials; write the login anywhere; copy session storage or IndexedDB; add UI (7.5).

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|---|---|---|---|
| Signed in, opt-in | cookie-based login | tests start signed in; no trace | N/A |
| Opt-in off | signed in | tests start signed out; traces | N/A |
| Nothing to copy | no browser or no stored data | no run | 409, nothing stored |
| Other sites' cookies | ads in the context | not copied | N/A |
| Test logs out | first of two tests | next test gets the same copy | site may reject it |
| Search for secrets | after a run | cookie value in no file, log or result | N/A |

</frozen-after-approval>

## Code Map

- `contracts/src/contracts/runner_api.py` -- `RunManifest` 140 / `RunTestsRequest` 155 carry `reuse_login` (hashed with the manifest); `RunResult` 191 gets `login_reused`, omitted when false; a Runner "has a login" question and answer.
- `backend/app/v1/execution/{schemas,routes,runs}.py` -- `StartRunRequest` 17; check before `run_tests` in `runs.start` (nothing stored on refusal); `_failed` 140 and `_imported` 176 keep the flag.
- `backend/app/utils/runner_client.py` -- `run_tests` 210, `run_active` 238 as the pattern for the question.
- `runner/app/worker.py` -- `_run_job`; `_contexts[session_id].context.storage_state()` must be read on the worker thread; an unqueued job like `allow` answers the question.
- `runner/app/run_tests.py` -- `_run_case`: `Popen` with `pass_fds` (Linux), only the fd number in `spec.json`; the trace and "could not be saved" note.
- `runner/app/job_conftest.py` -- `context` fixture: `new_context(storage_state=...)`; no `tracing.start`. Pytest captures fd 0, so don't use stdin.

## Tasks & Acceptance

**Execution:**
- [x] `contracts/`, `backend/` -- flag, refusal, record; pytest per matrix row.
- [x] `runner/` -- read, pipe, apply, no trace; real-browser tests with a cookie login fixture, including a search of files and logs for the cookie value.
- [x] `ARCHITECTURE-SPINE.md` (AD-20), `runner/README.md`; regenerate frontend types.

**Acceptance Criteria:**
- Given a hand login in the Runner browser, when a run opts in, then its tests reach the signed-in page without any credential in the plan or code.

## Implementation Notes

- The Runner answers `POST /has_login` (bool only); the backend refuses with 409 `no_login` before writing anything.
- The manifest also carries `login_origins` (the code's origins), so the Runner applies the same test as the refusal when the run starts.
- Beyond the spec, so that a failing test cannot put the login in a file or result: with a reused login the pytest output is discarded (a killed test has no stack), and stored values of 8+ characters are replaced by `[hidden]` in messages and stacks.
- Verified: backend and contracts 413 passed, 2 skipped, ruff check clean; runner 65 passed, ruff clean (Linux Docker); frontend tests, lint, `tsc -b` clean. The hardened Runner container was driven over HTTP with a throwaway cookie site: opted-in tests signed in without traces, no file in `/exchange`, `/tmp`, `/dev/shm` and no log line held the cookie.
- Open: the manual check with a hand login on a copy of `data/` (epic end).

- Independent re-run: backend and contracts 413 passed, 2 skipped, ruff clean; runner 65 passed, ruff clean; frontend 97 passed, lint and `tsc -b` clean; diff reviewed. Manual check with a real hand login is left for the end-of-epic test.

## Spec Change Log

## Review Triage Log

## Design Notes

Code can't know whether stored data means "signed in"; sites set cookies for visitors too. The refusal only catches the empty case, and an expired or missing login shows up as failed checks.

## Verification

**Commands:**
- backend and contracts in Linux Docker: `uv run pytest -q`, `uv run ruff check . ../contracts`
- `runner` in Linux Docker: `uv run pytest -q`
- `frontend` (types only): `npm test`, `npm run lint`, `npx tsc -b`

**Manual checks:**
- In the real containers on a copy of `data/`: sign in by hand, run with the opt-in, then search `data/`, the exchange volume and logs for the cookie value.
