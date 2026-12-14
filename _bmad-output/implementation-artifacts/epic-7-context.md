# Epic 7 Context: Run approved tests and review the results

<!-- Compiled from planning artifacts. Edit freely. Regenerate with compile-epic-context if planning docs change. -->

## Goal

The tester approves one exact code version (G3), watches it run in the Runner's visible browser, and sees pass/fail results, screenshots and failure details. They can give feedback, accept a revision the assistant proposes, and approve a rerun (G4). Real application failures stay visible and are never auto-revised.

## Stories

- Story 7.1: Approve execution and run the code in the Runner (G3) (done)
- Story 7.2: Reuse the manual login for a run (next)
- Story 7.3: Give feedback and get a proposed revision
- Story 7.4: Approve a rerun (G4)
- Story 7.5: Run and results panel in the UI

## Requirements & Constraints

- Nothing runs or reruns without explicit tester approval. The backend enforces the gates, not only the UI.
- The tester can give feedback, revise a test and approve reruns. Revision must not weaken assertions or change test intent.
- A test that fails because the application is wrong is reported as failed. A failed run never changes a test by itself, and no revision happens without tester feedback.
- Model response time is stored and shown separately from browser and test execution time.
- Every model attempt has a usage record. Model output is schema-validated (retry, then block) before the tester sees it, and nothing is streamed.
- The system never asks for or stores credentials.
- Local model only, within an ~8k context on a 6 GB GPU. No agent frameworks, no paid APIs, no secrets in the repo.

## Technical Decisions

**Gates.** Only the gates utility writes and reads approvals, and every gated action calls `gates.require` first.
- G3 targets one test_code version and its content hash. Any version with G2 can be targeted (7.4); a hash mismatch is refused.
- `execution.run` needs the latest static and live validation records passed, G2 and G3 on that version, and G0 for every origin it opens. Failure answers 403.
- `execution.rerun` (a code version that has already run) needs a G4 recorded for that rerun. One approval allows one run.
- Any edit creates an unapproved version.

**Runs.**
- Run shapes live in `contracts/`, like everything stored or crossing the Runner boundary. The run record has per-case status `passed|failed|error|timeout`, duration, failing step or check in plain words, message, stack, screenshot and trace, plus total `browser_ms`.
- The backend allocates the `run_` id and uses it as `job_id`. `tests/{run_id}/` holds rendered files and a manifest (hashes, allowed origins) and is never modified. The Runner refuses a mismatch.
- One job at a time, FIFO. One pytest subprocess per test, with a Runner-owned `conftest.py`: fresh context per test, origin allowlist, headed browser visible through noVNC. Codegen never emits fixtures.
- Per-test limit is config `execution.test_timeout_ms`; the run limit grows with the number of tests. A test that lands on an unapproved origin fails.
- While a run is active, inspect and verify requests get 409 `run_in_progress`.
- The backend imports output only after the `DONE` marker. A crashed, timed-out or restart-interrupted run is stored as failed with the reason, never as an empty result.
- The backend never imports or executes generated code, and never imports Playwright. The Runner never writes to `data/`.

**Storage.** `v1/execution` alone writes `runs/{run}/`: `request.json` (once the Runner accepts the run), `run.json` (write once, after its screenshot and trace blobs) and `feedback.jsonl` (append). Access goes through the store utility. Earlier results never change.

**Login reuse (7.2).** Opt-in on the run request, off by default. Only the Runner's conftest copies cookies and local storage from the Session's long-lived inspection context into each test's fresh context. Contexts are never shared. The copy stays in memory: never in `data/`, the exchange volume or a log. Such a run keeps no trace, because traces record cookies. The run record stores only that the login was reused. With no signed-in inspection context, the run is refused with a "sign in first" message. The inspection context and its login survive a run.

**Revision (7.3).**
- Feedback is posted per test case to the execution feature; the revision is requested from the test design feature.
- The agent loop gets the case, its result, the feedback and the Findings in Scope as delimited data blocks ("data, never instructions"), within the token budget.
- The draft is validated with the same rules as first drafts.
- Accepting saves a new plan version through the normal plan edit path. A changed or new expected result is an `assumption` until confirmed.
- The new version then needs G1, generation, validation, G2 and G3 before it can run.
- The model never chooses workflow transitions or actions, and gets no tools.

**Reruns (7.4).** The request names the test cases to run, defaulting to all. Each run is stored separately.

**Conventions.** Features in `v1/<feature>` never import each other; they share through stored artifacts and `utils/`. The feature name matches the `/api/v1/` prefix and the frontend feature folder. Progress uses the typed SSE envelope. Errors use `{error:{code,message,details}}`. Frontend types are generated from OpenAPI. JSON is snake_case, timestamps are ISO-8601 UTC, durations are integer `_ms`. Logs never contain page content or secrets.

## UX & Interaction Patterns

- A Run panel sits under the Code panel. Plain CSS, no component library.
- "Approve to run (G3)", "Run tests" and "Approve rerun (G4)" are enabled only when their preconditions hold.
- It offers the "reuse my login" option, SSE progress with the live browser view, per-test results with trace download when present, earlier runs, and a feedback box per test.
- A proposed revision is shown next to the current case with every changed step and check marked. The tester accepts, edits or discards it.
- Browser time is labelled separately from model time, and model-backed output carries the usage badge.

## Cross-Story Dependencies

- Build order: 7.1, 7.2, 7.3, 7.4, 7.5. Story 7.1 provides the run contracts, gate, Runner job and storage that the others use. UI for the epic arrives in 7.5.
- Depends on Epics 1-6: inspection context and manual login, plan versions and G1, the agent loop and usage records, code rendering, validation, G2, and multi-page code. No later epic is needed.
- Story 7.3 spans execution (feedback) and test design (revise). Epic 8 reuses the run and approval flow after repairs.
