---
title: 'Story 6.4: Live locator verification in the Runner'
type: 'feature'
created: '2026-12-13'
status: 'done'
route: 'dispatch'
review_loop_iteration: 0
context: ['{project-root}/_bmad-output/implementation-artifacts/epic-6-context.md']
baseline_commit: '4b930884b94b27d265fb54eab0d59d140973ae58'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Generated locators are only checked against the stored Inspection (6.3); nothing shows they still match exactly one element on the live page, which the brief requires before execution and G2 (6.5) depends on.

**Approach:** A new Runner job loads the Inspection's `final_url` in the Session's inspection context and counts each member's locator; `POST /api/v1/codegen/code/{code_id}/verify {version}` runs it as a background job with SSE progress and appends a `kind: "live"` record to `validation.jsonl`.

## Boundaries & Constraints

**Always:**
- `gates.require("runner.load_url", session_id, url)` before anything is sent; `url` = `final_url or requested_url`. The Runner gets `gates.approved_origins(session)` and keeps its route allowlist (AD-15).
- The Runner uses the Session's long-lived inspection context (manual login applies, AD-20), waits as inspection does (`load`, then networkidle), and counts with the same `locators.playwright_locator(...).count()` (a selector error counts 0). It writes `out/{job_id}/result.json`, then `DONE`, in the FIFO queue.
- The record passes only if the page loaded fully and every member's count is exactly 1. It stores each member's count, `final_url`, and `browser_ms` (browser time, never model time). A problem per member with count != 1 (rule `locator_live`); if `final_url` differs from the requested URL, the message says the page redirected and to sign in by hand in the visible browser and verify again.
- Every failure appends a failed record, never a passed one: unreachable (rule `unreachable`), load timeout or no `DONE` in time (`timeout`), Runner unreachable/refusing/invalid result (`runner_error`), missing G0 (`gate`, then the request still answers 403).
- Checks with no element target have no member and are exempt (AD-13). The page is loaded even when the version has no members.
- Only `v1/codegen` writes `validation.jsonl`; only `runner_client` talks to the Runner.

**Never:** run the generated code; click, fill or otherwise act on the page; change inspection/reinspect behaviour; change static validation results; build swaps, G2 or UI (6.5, 6.6); touch `frontend/`.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| All unique | verify vN, every locator matches 1 | 202 `{job_id: vfy_…}`; SSE progress; job_done `{result_kind "validation", result_id code_id, result_version N}`; live record `passed true`, counts, browser_ms | N/A |
| Duplicate / gone | a locator matches 2 or 0 | record `passed false`, `locator_live` problem with member and count | N/A |
| Redirected | page lands on another URL, counts 0 | failed record, message mentions the redirect and manual sign-in | N/A |
| Unreachable / slow | navigation fails or times out | failed record with the reason; job_done | N/A |
| Runner down | connection refused / HTTP error / bad result / no DONE | failed record `runner_error` or `timeout`; job_done | logged |
| No G0 | origin not approved in the session | failed `gate` record; nothing sent to the Runner | 403 `gate_not_satisfied` |
| Unknown | bad code_id / version | — | 404 `test_code_not_found` / `version_not_found` |
| Read | `GET …/validation?version=n` | `{version, static, live}`, latest of each or null | N/A |

</frozen-after-approval>

## Code Map

- `contracts/src/contracts/`: `ids.py` add `vfy` prefix; `runner_api.py` add `LocatorToCheck {member, strategy, args}`, `VerifyLocatorsRequest {job_id, session_id, url, allowed_origins, locators, load_timeout_ms}`, `MemberCount {member, match_count}`, `LocatorCheckResult {job_id, session_id, final_url, counts, browser_ms, status: "ok"|"unreachable"|"timeout"|"runner_error", reason}`; `models.py` `ValidationRecord.kind` adds `"live"`, plus optional `counts`, `final_url`, `browser_ms` (old static lines must still load).
- `runner/app/api.py` -- `POST /verify_locators` (202 `JobAccepted`, same 409/422 checks as `_accept`). `runner/app/worker.py` -- job kind `verify` beside inspect (reuse `_session`, out_dir handling, crash → result + DONE; `job_done` `result_kind "locator_check"`). New `runner/app/verify_page.py` -- load + count; reuse `inspect_page.unreachable_reason`, `NETWORK_IDLE_MS`, `JobDeadline`, `locators.playwright_locator`. Do not refactor `inspect()`.
- `backend/app/utils/runner_client.py` -- `verify_locators(...)` (gate + approved origins like `_load`), `read_check_result(job_id)`; `_job_dir` accepts `vfy_`. `finished_jobs()` stays `ins_` only.
- `backend/app/v1/codegen/verify.py` (new) -- background job via `utils/jobs.start(job_id, session_id, runner)`: send, relay Runner `job_queued`/`job_progress` with `job.emit` (mirror `v1/inspection/jobs.events` relay), poll `result_ready` up to `runner.job_timeout_ms`, build and append the record, `cleanup`. `validate.py` -- reuse `validation_path`, `latest_record(kind=...)`.
- `backend/app/v1/codegen/routes.py`, `schemas.py` -- `POST /code/{code_id}/verify`, `GET /events/{job_id}` (as `test_design` does), `CodeValidation.live`. `backend/app/main.py` -- cancel jobs on shutdown if not already covered by `utils/jobs`.
- Architecture spine: AD-19 API list adds `/verify_locators`; ids convention adds `vfy_`.
- Tests: `backend/tests/test_codegen_verify.py` (fake Runner via `runner_client.transport`, pattern in `test_inspection.py`); `runner/tests/test_verify.py` + `runner/tests/fixtures/duplicates.html` (two identical "Submit" buttons, `worker` fixture).

## Tasks & Acceptance

**Execution:**
- [x] contracts -- shapes, prefix, round-trip tests.
- [x] runner -- endpoint, job, `verify_page.py`, tests (unique, duplicate → 2, missing → 0, unreachable, redirect, blocked origin, session cookie reused, DONE last).
- [x] backend -- `runner_client`, `verify.py`, routes, schemas, tests for every I/O row.
- [x] spine -- the two lines.

**Acceptance Criteria:**
- Given a manual login in the Session's inspection context, when verify runs, then the page is counted logged in.
- Given existing inspection and static-validation tests, when the suites run, then they pass unchanged.

## Verification

**Commands:**
- backend, in Linux: `uv run pytest -q`; `uv run ruff check . ../contracts`.
- runner, in the Playwright image (`mcr.microsoft.com/playwright/python:v1.65.2-noble`, `RUNNER_HEADLESS=true`): `pytest -q` in `runner/`; `ruff check .`.

## Implementation Notes

- Implemented by a dispatched subagent from this spec only; verified against a snapshot (`git stash create` → `11c4c019e9f50636b8b0be928ad99a580db167ce`) plus copies of the untracked files. Changed: `contracts/src/contracts/{__init__,ids,models,runner_api}.py`, `contracts/tests/test_contracts.py`, `runner/app/{api,worker}.py`, new `runner/app/verify_page.py`, `runner/tests/{test_api,test_verify}.py` + `fixtures/duplicates.html`, `backend/app/utils/runner_client.py`, `backend/app/v1/codegen/{routes,schemas,validate}.py`, new `backend/app/v1/codegen/verify.py`, `backend/tests/{test_codegen_validate,test_codegen_verify}.py`, the architecture spine (two lines), and `runner/README.md` (added in verification).
- Spec conflict resolved by the subagent: the "Read" row's `{version, static, live}` required adding `"live": None` to two 6.3 assertions, and a contracts test that rejected `kind="live"` now rejects an unknown kind.
- Verification: backend 327 passed, 2 skipped (pre-existing `RUN_OLLAMA_TESTS`); Runner 40 passed in the Playwright image with a real browser; `ruff check` clean. Every I/O matrix row has a passing test.
- End to end (separate compose project, real headed Runner, copy of `data/`): real plan `tp_01M9REFJ…` v5 → live record passed, 3 members each matching 1, browser_ms 1319, SSE progress then `job_done`; a hand-made v2 with a nonexistent selector → failed record, `locator_live` naming `username_input`, count 0, with file and line. No `out/` folders left behind.
- Allowed by the spec's rule, noted for review: a redirected page where every locator still matches once passes; a version with no members passes once the page loads.
- For 6.5 (G2): if the backend stops mid-job no live record is written, so an earlier record stays the latest for that version. A live pass also goes stale if the site changes; G2 reads the latest record only.
