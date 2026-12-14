# Epic 10 Context: Package the final submission

<!-- Compiled 2026-12-15 from epics.md (Epic 10), the course brief, HANDOFF.md, deferred-work.md and the code as built after Epic 9. Edit freely. -->

## Goal

A grader can set the system up from a clean clone and check it without us: setup steps, architecture and limitations as built, model/resource configuration with rate limits, approved test cases and generated code, run evidence with screenshots, a repair with its evidence, model usage logs, and a demo script that covers the brief's whole required sequence plus the creative bonus. Rubric: "Integration and code defense" (2 pts) and the brief's Phase 2 "What to submit" list. Epic 10 is documentation, evidence and rehearsal. It adds no product features.

## Stories

- 10.1 Setup, architecture and limitations (README, `docs/design-document.md`, `docs/resources.md`, benchmark rerun on the M5, `gen:types` cleanup)
- 10.2 Evidence package (real runs against https://automationexercise.com/ and the demo site, scrubbed)
- 10.3 Demo script and rehearsal (required sequence + bonus, clean setup, a site we didn't build, short recording, Phase 2 submission folder)

Build order: 10.1, 10.2, 10.3.

## What is built (Epics 1–9, all done)

Backend features in `backend/app/v1/`: `inspection`, `session`, `assistant`, `test_design`, `codegen`, `execution`, `maintenance`, `versions`, `usage`. Shared code in `backend/app/utils/` (`store`, `gates`, `model_client`, `agent_loop`, `prompting`, `confidence`, `code_render`, `locator_choice`, `runner_client`, `versioning`, `run_state`, `jobs`, `events`). Frontend features in `frontend/src/features/` with the same names, plus `shell/BrowserView.tsx` (embedded noVNC live view). Runner in `runner/app/` (`worker.py`, `job_conftest.py`, `run_tests.py`). Shared shapes in `contracts/src/contracts/`. Demo site in `demo-site/{original,modified}` served by the `demo-site` compose service (four services in total: backend, frontend, runner, demo-site).

Model calls in Phase 2 (`feature` field of `usage/model_calls.jsonl`): `assistant` (Scope summary, clarification, suggestions), `test_design` (plan draft, plan clarification, revision after feedback; the kind is the `mode` of the linked `sessions/{ses}/responses/{resp}.json`), `maintenance` (repair explanations, written automatically after a compare). Code generation makes **no** model call: code is rendered from templates (`utils/code_render.py`). Reused results are recorded with `reused: true` and excluded from averages (Story 9.3).

Gates as built: G0 origin, G1 plan version (no open `assumption`), G2 code version (after static + live validation), G3 execute, G4 rerun of the same code version, G5 repair (the repaired version counts as G2-reviewed but needs validation and G3). Restore (9.2) appends an unapproved version.

Useful read endpoints for evidence (all under `/api/v1`): `session/{ses}`, `session/{ses}/inspections`, `inspection/{ins}/export`, `inspection/{ins}/screenshot`, `test_design/plans?session_id=`, `test_design/plans/{tp}` (+ `?version=`), `codegen/code?…`, `codegen/code/{code}` (returns `files`, the rendered `.py`), `codegen/code/{code}/validation`, `execution/approvals`, `execution/runs`, `execution/runs/{run}`, `execution/runs/{run}/feedback`, `execution/runs/{run}/cases/{tc}/screenshot`, `…/trace`, `maintenance/repairs`, `maintenance/repairs/{rep}`, `versions/{kind}/{id}`, `versions/{kind}/{id}/diff?from=&to=`, `usage/{ses}` (per-call + averages), `usage/{ses}/export`.

## Data layout (`data/`, gitignored, bind-mounted into the backend)

```text
sessions/{ses}/session.json, approvals.jsonl, responses/{resp}.json
inspections/{ins}/inspection.json, screenshot.png, crops/
artifacts/test_plan/{tp}/v{n}.json, proposals.json
artifacts/test_code/{code}/v{n}.json, validation.jsonl
artifacts/repair/{rep}/v{n}.json
runs/{run}/request.json, run.json, feedback.jsonl, screenshots/{tc}.png, traces/{tc}.zip
usage/model_calls.jsonl
```

This laptop's `data/` holds only one small session from 2026-12-14 (one model call). Old sessions from the previous laptop are not here. Evidence must be produced fresh.

## What the docs say today vs what is built (stale facts)

- `README.md`: title says "(Phase 1)"; "Use it" stops at the Scope summary; no Phase 2 workflow (plan, code, run, maintenance, history, usage averages); troubleshooting says later calls take "about 4 s on average" (RTX 3060 figure); "Development" lists native backend tests (fine on macOS/Linux; on Windows they fail with an fsync PermissionError and must run in Docker, see HANDOFF).
- `docs/design-document.md`: "Phase 1, Week 9" status line; §3 has only the Phase 1 data flow; §7 hardware is RTX 3060 / i7 / 14 GB with Phase 1 figures; §9 says compose starts "frontend, backend and Runner" (now also demo-site); §10 limitations are stale: "the model fills only steps and assertions" (now no model in codegen), "pages behind a login during test runs aren't handled yet" (Story 7.2 built it). No "changes since Phase 1" section, no "how to read a generated test", no "where each part lives". §6 point 2 was already updated to template-only generation.
- `docs/resources.md`: hardware table already says Apple M5, 10 cores, 24 GB unified, Metal. The benchmark table between `<!-- benchmark:start -->` / `<!-- benchmark:end -->` is still the Phase 1 RTX 3060 run (2026-11-20, 66.5 tok/s, 3,893 MiB VRAM); a note says to rerun. Spot checks on the M5 (2026-12-14): ~48 tok/s, two-page plan in 25 s, three repair explanations 23–33 s. No Phase 2 call figures; "Keep both roles on the same model in Phase 1".
- `config.toml`: `[ollama] hardware = "Apple M5 24GB"` already updated. `contracts/.../models.py:ModelCallRecord.setup` description still gives an RTX 3060 example (cosmetic, not worth an app change).
- `backend/scripts/benchmark.py`: measures Scope summaries only, on bench pages; samples VRAM with `nvidia-smi`, which does not exist on the M5 (peak will be `None`/"n/a"); the rendered footnote talks about `nvidia-smi`.
- `docs/demo-script.md`: Phase 1 script (5 min, signup bench page); says "all three services".
- `docs/samples/`: Phase 1 samples (inspection + model calls from the RTX laptop).
- `phase1-submission/` + `phase1-submission.zip` (repo root): the Phase 1 package (README, SUBMISSION.md mapping each brief item to a file, config.toml, docker-compose.yml, docs/). Its SUBMISSION.md names a `source-code.zip` and "add the video file here" that are not in the folder. Phase 2 reuses this shape as `phase2-submission/`.
- Week 9 feedback: **not recorded anywhere** in the repo or planning artifacts. The design document must say what changed after it, so the human has to supply it.

## Evidence: how it can be produced

Real containers on a fresh data folder, never on the real `data/`: separate compose project (`-p tptev`), an override file mounting a temp data folder at `/app/data`, `down -v` and delete afterwards. Flows: the demo site flow in HANDOFF ("For the Epic 8 run") gives the full maintenance story (button and log-out `changed`, "Remember me" `ambiguous`, forgot-password `missing`, username/password `unchanged`). automationexercise.com has no modified version, so it gives inspection → plan → code → run → feedback → revise → rerun only. Session changes need `If-Match: <rev>`; find plans with `GET /api/v1/test_design/plans?session_id=`.

## Secrets, cookies and personal data

- No API keys exist (`[cloud] enabled = false`, key only in gitignored `.env`). `.env` must never enter a package.
- Login reuse (7.2) copies cookies and local storage in memory only, writes no trace and hides stored values in messages. But **ordinary runs record Playwright traces** (`runner/app/job_conftest.py:134`, `snapshots=True`), and traces can contain request headers, cookies and page snapshots. Third-party sites set visitor cookies.
- Screenshots may show account details; the model call log holds no prompt text; `session.json` holds goal, scope and filters.
- Do not use a real personal account on any site. Use the made-up demo account (`student` / `Password123`).

## Tooling

- `gen:types` (`frontend/package.json`): `npm --prefix tools/typegen install … && node tools/typegen/gen.mjs`. On Windows, `npm install` there adds a stray `"frontend": "file:../.."` to `frontend/tools/typegen/package.json` and its lock file (cause not confirmed; see `deferred-work.md`). On macOS (9.4) it left the files unchanged. The epic's cleanup: make the script unable to edit those files, then check type generation still works.
- Tests on macOS run natively: `cd backend && uv run pytest -q && uv run ruff check . ../contracts`; `cd frontend && npx vitest run && npm run lint && npx tsc -b`. Runner tests run in the built runner image (HANDOFF). No git repo here, so "unchanged" checks use checksums (`shasum`) taken before and after.

## Known limitations to document (from HANDOFF and specs)

Weak-name matching can pass the 0.6 threshold (a "Help" link replaced by "Home" scores ~0.64, proposed `changed`; G5 and the reject option are the safety net); redirects to unapproved origins fail a test but are not blocked; login reuse copies cookies and local storage only (no session storage or IndexedDB) and records no trace; screenshots may show account details; the local model can ignore part of the feedback; one tester, one machine, one model loaded, calls serialized; a full redesign produces clarifications, not repairs.

## Constraints

No paid APIs, no agent frameworks, no secrets in the repo. Keep app-code changes to the `gen:types` script line unless a rehearsal finds a real bug (then a separate, approved fix). Never commit; the human commits.
