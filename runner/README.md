# Runner

Isolated, hardened Playwright container (spine AD-11, AD-13, AD-15, AD-19, AD-20).
Headed Chromium on Xvfb, shown through noVNC on `127.0.0.1:6080`; HTTP API on
port 8100, reachable only on the internal compose network. Uses the shared
`contracts/` package for every request, result and event.

## Layout

| File | What it does |
| --- | --- |
| `app/api.py` | FastAPI: `GET /health`, `POST /inspect`, `POST /reinspect`, `POST /inspect_current`, `GET /blocked`, `POST /allow_origins`, `POST /verify_locators`, `POST /has_login`, `POST /run_tests`, `GET /runs/{job_id}`, `POST /close`, `GET /events` |
| `app/worker.py` | One worker thread, FIFO queue, one job at a time; owns the browser and one context per session; origin allowlist; keeps the browser usable by hand while idle |
| `app/inspect_page.py` | One inspection: load, extract, locators, screenshot, crops; failure states |
| `app/verify_page.py` | One locator check: load the page, count each locator; nothing is clicked or typed |
| `app/extract.py` | Deterministic JS extraction of interactive elements into Findings |
| `app/locators.py` | Locator candidates, live match counts, ranking and reliability |
| `app/events.py` | Thread-safe SSE fan-out with replay of recent events |
| `app/exchange.py` | Files on the exchange volume |
| `entrypoint.sh` | Xvfb :99, x11vnc, websockify/noVNC :6080, then uvicorn :8100 |

## API

- `POST /inspect` and `POST /reinspect` take a `contracts.InspectRequest` and answer
  `202` with `contracts.JobAccepted`. Both use the session's long-lived browser
  context (created on first use), so cookies from a manual login in the noVNC view
  are kept. `409` if the `job_id` is already known; `422` for an unsafe `job_id`
  (allowed: `[A-Za-z0-9_-]{1,64}`).
- `POST /inspect_current` takes an `InspectRequest` with `current_page: true` and no `url`. Nothing is
  loaded: the newest open tab of the session's context is inspected as it is, and the result names its
  address (`current_page: true` in `InspectionResult`; the backend checks that origin before storing).
  An empty or error tab, an unapproved origin, or no open page gives `unreachable` with no Findings.
- `GET /blocked?session_id=...` returns `contracts.BlockedOrigins`: origins a **tab navigation** was
  blocked for and that are not allowed yet. Blocked subresources and frames are not listed.
- `POST /allow_origins` takes `contracts.AllowOriginsRequest` and replaces the open context's allow-list
  (`{"session_id", "applied"}`); it is queued behind running jobs. The tester then navigates again.
- `POST /verify_locators` takes a `contracts.VerifyLocatorsRequest` (`vfy_` job id) and writes a
  `contracts.LocatorCheckResult` to `out/{job_id}/result.json`, then `DONE`. With `current_page: true`
  (Story 6.8) nothing is loaded or reloaded: the locators are counted on the newest open tab, and
  `final_url` is its address (the backend checks it before recording). An empty or error tab, an
  unapproved origin, or no open page gives `unreachable` with no counts.
- `POST /run_tests` takes a `contracts.RunTestsRequest` (`run_` job id) and runs `tests/{job_id}/`
  (Story 7.1, see "Test runs"). `GET /runs/{job_id}` answers `{"job_id", "active"}`: whether that run
  is still queued or running.
- `POST /has_login` takes a `contracts.LoginCheckRequest` and answers `{"session_id", "available"}`: whether
  the session's context holds a cookie or local storage for one of the origins (Story 7.2). It is queued
  behind running jobs. Nothing of the login is returned.
- `POST /close` takes `contracts.CloseRequest` and returns `{"session_id", "closed"}`.
- `GET /events?job_id=...` streams `contracts.SseEvent` envelopes
  (`job_queued`, `job_progress` with steps `load`, `extract`, `locators`,
  `screenshot`, then `job_done` or `job_failed`). Recent events are replayed to a
  client that connects late. Without `job_id`, all jobs are streamed.

## Test runs

The backend writes `{EXCHANGE_DIR}/tests/{run_id}/` (the rendered `pages/` and `tests/` files and
`manifest.json`, a `contracts.RunManifest`) and never changes it. The request names the manifest's
hash. `app/run_tests.py` reads the files once, checks them against the manifest, and writes them to
a private folder under `/tmp` with `app/job_conftest.py` as `conftest.py`. Any mismatch runs nothing:
the result has a `reason` and no cases.

- One `python -m pytest` subprocess per test, headed unless `RUNNER_HEADLESS`, with a minimal
  environment. A hung or crashed test costs only itself.
- The conftest gives each test a fresh context with the inspection settings, aborts requests to
  unapproved origins, and fails a test whose page lands on one (a redirect passes the route handler).
- Per-test limit: `test_timeout_ms`, counted from the start of the test body. Starting the browser
  has 60 s before it and saving the evidence 30 s after it. The whole run: `run_timeout_ms`.
- The Session's inspection browser is separate and keeps being served while tests run, so a manual
  login survives. Test contexts never see its cookies, unless the run reuses the login (below).
- Result: `out/{run_id}/result.json` (`contracts.RunResult`), `cases/{tc_id}.png` (end of test) and
  `cases/{tc_id}.zip` (Playwright trace), then `DONE`. A killed test has no screenshot or trace and
  says so in `note`. Progress events have step `test` with `done` and `total`.
- `/allow_origins` and `/close` are queued behind a run, like behind any job.

### Reusing the manual login

With `reuse_login` (in the request and the manifest), the worker reads the session context's
`storage_state()` once at the start of the run and keeps the cookies and local storage of
`allowed_origins`. Each test subprocess reads the same copy from an inherited pipe (`pass_fds`, so
this needs Linux; `spec.json` holds only the descriptor number) and passes it to `new_context()`.

- Nothing is written: no file, environment variable, argument or log holds it.
- No trace is recorded and the pytest output is discarded, so a killed test has no `stack`.
- Failure messages and stacks have stored values of 8 characters or more replaced by `[hidden]`.
  Screenshots show whatever the signed-in page shows.
- Session storage and IndexedDB are not copied.
- With nothing stored for the manifest's `login_origins` (the code's origins), nothing runs.

## Hand use between jobs

The tester clicks, types and submits in the noVNC browser. Playwright's sync API runs route handlers
only while the worker thread is inside a Playwright call, so the idle worker waits inside one
(`Worker._pump`, 50 ms at a time); without it a navigation hangs until the next job. A dialog opened
between jobs (`alert`, `confirm`) is left for the tester; a job that starts while it is open dismisses it.

## Exchange layout

```
{EXCHANGE_DIR}/out/{job_id}/screenshot.png          full-page screenshot (absent if the page was unreachable)
{EXCHANGE_DIR}/out/{job_id}/crops/{finding_id}.png  one per rendered Finding (not for hidden ones)
{EXCHANGE_DIR}/out/{job_id}/result.json             contracts.InspectionResult
{EXCHANGE_DIR}/out/{job_id}/DONE                    empty, written last
```

A test run's folders are described under "Test runs".

`result.json` and `DONE` are written for **every** job, also when it fails
(a crash gives status `unreachable` with a "Runner failed" reason).
`inspection.inspection_id == job_id`, `inspection.session_id` is the request's.
Paths inside the result are relative to `out/{job_id}/`: `"screenshot.png"`,
`"crops/f_001.png"`.

## Statuses

`unreachable` (navigation failed; reason names the net error and likely causes) >
`timeout` (load took longer than `load_timeout_ms`, or the job hit `JOB_TIMEOUT_MS`;
what had loaded is still extracted) > `login_required` (redirect to a login-like
path, or a visible password field with at most 8 visible elements on a page whose
URL is not itself a login page; `login_detected` is also true whenever a visible
password field is seen) > `partial` (inaccessible elements, extraction errors, or
visible iframes, which are not entered) > `complete`.

Visibility: `hidden` = not rendered for a sighted user (type=hidden, `hidden`,
display/visibility, opacity 0, zero size, off the page); `inaccessible` = rendered
but unreachable (inert, or covered at its centre by another element, checked in the
first viewport); otherwise `visible`. See `app/extract.py`.

## Environment

`EXCHANGE_DIR` (default `./exchange`), `RUNNER_HEADLESS` (default false; the
tests use true), `JOB_TIMEOUT_MS` (120000), `RUNNER_MAX_CROPS` (300).

## Run the tests natively

```sh
cd runner
uv sync
uv run playwright install chromium     # no --with-deps, no sudo
uv run pytest                          # headless
uv run ruff check . && uv run ruff format --check .
```

Run the API natively: `RUNNER_HEADLESS=true uv run uvicorn app.api:app --port 8100`.

## Container

`docker compose up --build runner`, then open `http://127.0.0.1:6080/vnc.html?autoconnect=1&resize=scale`
(the UI can embed that URL). Hardening is in `docker-compose.yml`: non-root,
`cap_drop: [ALL]`, `no-new-privileges`, read-only root with tmpfs `/tmp`,
`pids_limit`, `mem_limit`, `shm_size: 1gb`, `init`, only the `exchange` volume mounted.
