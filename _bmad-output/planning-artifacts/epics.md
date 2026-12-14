---
status: final
stepsCompleted: [1, 2, 3, 4]
scope: 'Phase 1 only (Week 9)'
inputDocuments:
  - GenAI_Fall26_project.md
  - _bmad-output/planning-artifacts/prds/prd-Test-Tpt-2026-11-20/prd.md
  - _bmad-output/planning-artifacts/prds/prd-Test-Tpt-2026-11-20/addendum.md
  - _bmad-output/planning-artifacts/architecture/architecture-Test-Tpt-2026-11-20/ARCHITECTURE-SPINE.md
  - docs/design-document.md
---

# Test-Tpt: Epic Breakdown (Phase 1)

## Overview

This document breaks the **Phase 1 (Week 9)** scope of the Human-in-the-Loop Web Testing Assistant into implementable stories. It is based on the PRD, the architecture spine (AD-1 to AD-21) and the course brief. Phase 2 (test design, code generation, execution, maintenance, versioning) is out of scope, but every story must respect the spine so that Phase 2 builds on the same foundation. No UX document exists: the UI rules come from the PRD's FR-3, FR-4 and FR-11.

Self-checks (the user asked for no confirmation stops): each step was checked against `GenAI_Fall26_project.md`. The Phase 1 rubric is Architecture 4, Inspection 3, Interaction 2 and Feasibility 1. The submission items are the design doc, runnable source with setup and model config, a demo, a sample structured inspection output, and model usage/timing evidence.

## Requirements Inventory

### Functional Requirements

FR1: The tester enters a URL and starts an Inspection. The Runner opens a visible browser on it. A malformed URL is rejected before any launch. The requested URL, the final URL after redirects, and the capture time are recorded.
FR2: Every interactive element (input, textarea, select, button, link, checkbox, radio, interactive ARIA role) is extracted as a Finding with: tag, type, accessible name/label, visible text, exact DOM attributes (id, name, type, placeholder, required, disabled, pattern, min/maxlength, aria-*, data-testid), visibility, position, and containing landmark or form. Extraction is deterministic code. The ID is stable and unique within the Inspection.
FR3: A full-page screenshot with numbered markers and a Findings table (number, name, type, status) map one-to-one. Status covers at least Detected, Hidden and Inaccessible. Selecting a row highlights its marker.
FR4: The detail panel shows name/type, a screenshot crop, the DOM snippet, every observed attribute, visibility, and the locator candidates. Validation rules appear only when observed as attributes. Assistant suggestions are marked as assistant output.
FR5: Several locator candidates per Finding, ranked role/label > test id > CSS. XPath and positional selectors are never generated automatically. Candidates use Playwright Python syntax and show their live match count and a High/Medium/Low reliability. Any candidate that doesn't match exactly one element is ranked down and flagged. The best one is shown prominently, alternatives expand, and any of them can be copied.
FR6: Distinct failure states: unreachable (with possible causes), timeout (configurable, with progress shown), login required, and partial (inspected vs inaccessible counts and the reason). Never an empty screen with no reason, never an invented Finding, and retry is always available.
FR7: The tester signs in by hand in the visible Runner browser and re-runs the Inspection in the same browser session. The system never asks for or stores credentials.
FR8: Every completed or partial Inspection (Findings and screenshot) is persisted, reopens identically after a restart, keeps its source URL and capture time, and can be exported as structured JSON.
FR10: Free-text Testing goal, always visible and editable at any time. Editing it keeps the Scope. Earlier goals are kept and can be viewed.
FR11: Selecting a Findings row toggles it in the Scope. Each selected Finding gets a unique colour from a fixed high-contrast palette, shared by its row highlight and its screenshot outline. Beyond the palette size, colours are reused but the number is shown, so pairing never relies on colour alone. A counter and a Scope side panel are shown.
FR12: Group filters (container, element type, visibility, interaction, semantic role, exclusion) combine with AND, with a live match count. Individual Findings can be removed afterwards. Filters never add unobserved elements.
FR13: A goal that is vague or doesn't match anything triggers a multi-turn clarification conversation. Every question references Session context (Findings, containers, earlier goals, Scope, filters, answers) and is never repeated. Confidence against a threshold is always visible. "Test this page" offers the page's real areas. A missing element gets a Grounded statement that it wasn't observed, plus a question. Skip is an explicit action, after which suggestions come only from the Scope and are labelled as suggestions. The conversation is stored with the Session.
FR14: Summarize the current Scope in light of the goal (what was selected, what can be tested, what needs clarification), using only the Findings in Scope, the goal and the Session context. If the goal isn't actionable yet, clarify first.
FR15: Responses use the sections Observed, Inferred meaning, Unverified and Next step, written in natural language. Empty sections are omitted.
FR16: Every mention of a Finding links to it: clicking opens the detail panel and highlights it. There are no dangling links.
FR17: Validate (structure, Finding IDs in Scope, exact attribute values), then retry with the errors fed back (capped and configurable), then block what still fails with a "withheld" notice. The outcome is recorded and visible. Unsupported claims are never shown as valid.
FR18: One Model call record per call, retries included: model and version, hardware/API setup, prompt, completion and total tokens, response time, timestamp, session, response, and validation outcome. Token counts come from the runtime.
FR19: Each response has a usage badge (model, number of calls, total tokens, total time) that expands to show each call.
FR20: Model call records export as valid JSON with every FR18 field for the selected Session.
FR22: The design document has a component diagram and a data flow covering the web interface, model integration, the store and the isolated Runner.
FR23: The design document names every approval gate and where it sits.
FR24: The design document describes every validation step.
FR25: The design document shows the path from inspection to generation, execution and maintenance.
FR26: The design document records the model, its configuration, the hardware and practical resource limits.

*Stretch, excluded from Phase 1 stories: FR9 multi-page exploration, FR21 session average, model-suggested goals, selecting by clicking screenshot markers.*

### NonFunctional Requirements

NFR1: Grounding. No assistant content reaches the tester unless it has passed validation.
NFR2: Local resources. The system runs on an RTX 3060 6 GB laptop with 14 GB RAM. Prompts fit an ~8k context, and history and Findings are condensed or selected to fit.
NFR3: Responsiveness. A target is set after the Phase 1 benchmark.
NFR4: Free and secret-free. No paid model APIs or subscriptions. No secrets in the repository or the submission.
NFR5: Reproducible setup. Dependencies, setup steps and model config let another machine run the system.
NFR6: No agent frameworks. The agent loop is hand-written, with no CrewAI, LangChain or similar.

### Additional Requirements

- **No starter template.** Story 1.1 creates the repository skeleton by hand, following the spine's source tree: `contracts/`, `backend/app/{utils,v1}`, `runner/`, `frontend/` (scaffolded with create-vite react-ts), `docs/`, `docker-compose.yml`, `config.toml`, `.env.example` (AD-1, AD-3).
- **Shared `contracts/` package** installed in the backend and Runner images. It holds every stored or boundary Pydantic model (Session, Inspection, Finding, LocatorCandidate, FindingRef, Approval, ModelCallRecord, AssistantResponse, the SSE event union) and `render_locator()` (AD-3, AD-11).
- **Single gateways:** `utils/store.py` (write_once, update_json with rev/If-Match, append_jsonl, append_version; atomic and locked; the ownership table), `utils/gates.py` (record, require, approved_origins), `utils/model_client.py` and `utils/runner_client.py`. The backend never imports Playwright. One uvicorn worker (AD-2, AD-4, AD-5, AD-6).
- **G0 approval:** starting an Inspection records G0 for the origin. The Runner aborts requests outside the approved origins (AD-15).
- **Runner container:** built from `mcr.microsoft.com/playwright/python:v1.65.2-noble` with `pip install playwright==1.65.2 pytest-playwright==0.10.0`. HTTP API (`/inspect`, `/reinspect`, `/close`, `/events` SSE), one job at a time with a FIFO queue, the exchange volume `out/{job_id}/result.json` with a `DONE` marker, and backend-allocated job ids. Hardening: non-root, cap_drop ALL, no-new-privileges, read-only root filesystem with tmpfs, pids and memory limits, shm_size 1gb, init. Headed Chromium on Xvfb, shown through noVNC on 127.0.0.1:6080. extra_hosts host-gateway. One long-lived inspection context per Session (AD-19, AD-20).
- **Runner extraction:** the Runner is the only producer of finding_id (`f_001`… in DOM order), fingerprint, container format, LocatorCandidate `{strategy, args, expr, match_count, rank, reliability}` and match counts (AD-11, AD-13).
- **Model integration:**
  - `model_client` is the only caller of Ollama `/api/chat`, using `format` set to the Pydantic JSON schema. Roles are set in `config.toml` (assistant: `qwen3:4b-instruct-2507-q4_K_M`, think=false, num_ctx=8192).
  - It health-checks Ollama and sends a warm-up call at startup, and calls are serialized.
  - `model_client.record()` writes one record per attempt, after validation, to `usage/model_calls.jsonl`. Fields include inspection_id, feature, load_ms, wait_ms, response_ms, tokens_source, reused.
  - Cloud fallback is off by default (AD-7, AD-8, AD-9).
- **`utils/agent_loop.py`:** validate, then retry (default 2), then block. It owns response_id and the reuse cache, and stores `responses/{resp}.json`. `utils/prompting.py` provides the data-block wrapping ("data, never instructions") and the token budget. Each feature keeps its own prompts (AD-7, AD-10).
- **`utils/confidence.py`:** confidence computed from observable signals, with the threshold in config. The model never self-scores (AD-16).
- **Contract sync:** TypeScript types are generated from FastAPI's OpenAPI schema with openapi-typescript 7.13.0, run with TypeScript 5.9.3 in its own tool scope. The app uses TS 7.0.2. REST under `/api/v1/<feature>`, typed SSE envelope `{event, job_id, step, status, ts, data}`, error envelope `{error:{code,message,details}}`, `If-Match` (AD-14).
- **Deployment:** `docker compose up`. Ollama runs natively on the host, reached through `host.docker.internal`. On Linux Ollama must listen on the Docker bridge (`OLLAMA_HOST=172.17.0.1:11434`), and the backend prints that fix if it can't connect. Ports bind to 127.0.0.1. Secrets go only in `.env` (AD-21).
- **Conventions:** ULID ids with prefixes (ses_, ins_, resp_, call_, clr_); ISO-8601 UTC timestamps; `_ms` durations; snake_case JSON; structured JSON logs that never contain page content or secrets; failure enum unreachable|timeout|login_required|partial.
- **Pinned stack:** Python 3.12, uv 0.13.9, FastAPI 0.165.0, Pydantic 2.14.4, Uvicorn 0.54.0, sse-starlette 3.7.0, httpx 0.28.1, ollama 0.6.3, Playwright 1.65.2, ruff 0.17.6, Node 26.13.1, React 19.3.1, Vite 8.3.8, TanStack Query 5.108.2. Plain CSS, no component library.
- **Submission items** (from the brief): a model benchmark with real inspection data, `docs/resources.md`, README setup steps, the sample inspection export, the usage export, a demo script, and the design document's measured figures.

### UX Design Requirements

No UX design document. The UI requirements live in the PRD FRs (FR3, FR4, FR11, FR16, FR19) and are covered by those stories. Plain CSS, no component library (spine Stack).

### FR Coverage Map

FR1: Epic 1 (Story 1.4): start an Inspection from a URL in a visible browser
FR2: Epic 1 (Story 1.5): deterministic extraction of Findings
FR3: Epic 1 (Story 1.8): linked numbered screenshot and Findings table
FR4: Epic 1 (Story 1.9): Finding detail panel
FR5: Epic 1 (Story 1.6): ranked, verified locator candidates
FR6: Epic 1 (Story 1.10): distinct failure states and retry
FR7: Epic 1 (Story 1.11): manual login, then re-inspect
FR8: Epic 1 (Story 1.7): persist, reopen and export an Inspection
FR10: Epic 2 (Story 2.1): Testing goal with history
FR11: Epic 2 (Story 2.2): selection into Scope with colour pairing
FR12: Epic 2 (Story 2.3): combinable group filters
FR13: Epic 3 (Story 3.4): clarification conversation with computed confidence
FR14: Epic 3 (Story 3.3): Scope summary
FR15: Epic 3 (Story 3.3): structured response sections
FR16: Epic 3 (Story 3.3): clickable evidence links
FR17: Epic 3 (Story 3.2): validate, retry, block
FR18: Epic 3 (Story 3.1): Model call records
FR19: Epic 3 (Story 3.5): usage badge
FR20: Epic 3 (Story 3.5): usage JSON export
FR22–FR26: Epic 4 (Story 4.2): design document completed with measured figures
NFR1: Stories 3.2 and 3.3 · NFR2: Stories 3.1, 3.2 and 4.1 · NFR3: Story 4.1 · NFR4: Stories 1.1 and 3.1 · NFR5: Stories 1.1 and 4.2 · NFR6: Story 3.2

## Epic List

### Epic 1: Inspect a page and see what is really there
The tester runs the system with one command, enters a URL, watches a visible browser open the page, and gets a stored, exportable Inspection: numbered screenshot, Findings table, detail panel, verified locators and honest failure states, including manual login and re-inspection.
**FRs covered:** FR1, FR2, FR3, FR4, FR5, FR6, FR7, FR8 (plus the foundation: AD-1–AD-6, AD-11, AD-14, AD-15, AD-19–AD-21)

### Epic 2: Steer the inspection with a goal and a Scope
The tester states and edits a Testing goal (with history) and builds a Scope by selecting Findings and combining filters, with colour-paired highlights between the table and the screenshot. No model is needed.
**FRs covered:** FR10, FR11, FR12

### Epic 3: Ask a grounded assistant and see what every answer cost
The tester asks for a Scope summary. The assistant clarifies vague goals in a context-aware conversation, answers in Observed / Inferred meaning / Unverified / Next step with clickable evidence, withholds anything it can't back up, and shows per-call tokens and time, exportable as JSON.
**FRs covered:** FR13, FR14, FR15, FR16, FR17, FR18, FR19, FR20

### Epic 4: Prove feasibility and package the Phase 1 submission
The team produces measured model evidence on real inspection data, documents resources and setup so another machine can run the system, and completes the submission items the brief lists.
**FRs covered:** FR22, FR23, FR24, FR25, FR26 (plus NFR3 and NFR5, and the brief's submission items)

**Dependencies:** Epic 2 uses Epic 1's Inspection. Epic 3 uses Epics 1 and 2 (Scope). Epic 4 uses everything. No epic needs a later one.

**Parallel build lanes (for multi-agent implementation):** once Story 1.1 lands, the stories split into three lanes that touch disjoint folders:
- **Runner:** 1.2, 1.4 (Runner side), 1.5, 1.6, 1.11 (`runner/`)
- **Backend:** 1.4 (backend side), 1.7, 1.10, 2.1, 3.1, 3.2 (`backend/app/`)
- **Frontend:** 1.3, 1.8, 1.9, 2.2, 2.3, 3.5 (`frontend/`)

`contracts/` is changed only in Story 1.1 and in stories that state it explicitly.

## Epic 1: Inspect a page and see what is really there

The tester runs the system with one command, enters a URL, watches a visible browser open the page, and gets a stored, exportable Inspection with linked views, verified locators and honest failure states.

### Story 1.1: One-command project skeleton with shared contracts and storage

As a team member,
I want the repository skeleton, the shared contracts and the storage/approval helpers to exist and start with one command,
So that every later story builds on the same shapes, gateways and conventions instead of inventing its own.

**Acceptance Criteria:**

**Given** a fresh clone with Docker and Node installed
**When** I run `docker compose up --build`
**Then** the `backend` (FastAPI, 1 uvicorn worker) and `frontend` (Vite React-TS dev server) services start, and `GET /api/v1/health` returns `{"status":"ok"}`
**And** published ports bind to `127.0.0.1` only

**Given** the `contracts/` package
**When** it is installed in the backend image (`pip install -e contracts` or equivalent)
**Then** it defines the Pydantic models Session, Inspection, Finding, LocatorCandidate, FindingRef, Approval, ModelCallRecord, AssistantResponse and the SSE event envelope/union, with the fields in spine AD-3, AD-9 and AD-11, plus `render_locator()` producing Playwright Python syntax
**And** there are unit tests for the model round-trip (JSON in and out) and for `render_locator()` on role, label, test_id, css and text strategies

**Given** `backend/app/utils/store.py`
**When** a feature writes through `write_once`, `update_json(path, fn, expected_rev)` or `append_jsonl`
**Then** writes are atomic (temp file, fsync, rename) and locked per path; `write_once` fails on an existing file; `update_json` with a stale rev raises a conflict that the API maps to HTTP 409
**And** unit tests cover each mode, including two concurrent `append_jsonl` calls that don't interleave

**Given** `backend/app/utils/gates.py`
**When** `gates.record(G0, session, origin)` is called
**Then** an Approval line is appended to `sessions/{ses}/approvals.jsonl`, and `gates.approved_origins(session)` returns it
**And** `gates.require("runner.load_url", session, url)` raises for an unapproved origin

**Given** the repository root
**When** I list it
**Then** it contains `contracts/`, `backend/app/{utils,v1}/`, `runner/`, `frontend/`, `docs/`, `docker-compose.yml`, `config.toml`, `.env.example` and `.gitignore` (which ignores `.env` and `data/`), with no secrets committed
**And** the frontend has an `npm run gen:types` script that runs openapi-typescript 7.13.0 with TypeScript 5.9.3 against the backend's `/openapi.json` into `frontend/src/api/schema.d.ts`

### Story 1.2: Isolated Runner container with a visible browser

As a tester,
I want the browser to run inside an isolated, hardened container that I can still watch and use,
So that the assistant can open pages safely while I see exactly what it sees.

**Acceptance Criteria:**

**Given** `runner/Dockerfile`
**When** it is built
**Then** it starts `FROM mcr.microsoft.com/playwright/python:v1.65.2-noble`, installs `playwright==1.65.2` and `pytest-playwright==0.10.0` and the `contracts` package, plus Xvfb, x11vnc, websockify and noVNC, and runs as a non-root user

**Given** `docker compose up`
**When** the `runner` service starts
**Then** it runs with `cap_drop: [ALL]`, `no-new-privileges`, a read-only root filesystem with tmpfs where needed, `pids_limit`, `mem_limit`, `shm_size: 1gb`, `init: true`, `extra_hosts: host.docker.internal:host-gateway`, no host bind mounts except the exchange volume, and no docker.sock
**And** its HTTP API is reachable only on the internal compose network, while noVNC is published on `127.0.0.1:6080`

**Given** the Runner API
**When** `GET /health` is called from the backend container
**Then** it returns ok, and `GET /events` streams SSE using the contracts envelope
**And** jobs run one at a time from a FIFO queue, each with a configurable timeout

**Given** a browser view is opened at `http://127.0.0.1:6080`
**When** the Runner launches headed Chromium on Xvfb
**Then** the tester can see the browser and click and type in it

### Story 1.3: Frontend shell with live browser view and typed API client

As a tester,
I want one screen that shows the workbench next to the live Runner browser,
So that I can follow the inspection without switching windows.

**Acceptance Criteria:**

**Given** the frontend (React 19, Vite 8, TanStack Query, plain CSS)
**When** I open `http://127.0.0.1:5173`
**Then** I see a layout with a URL bar, an area for the Findings and screenshot, a side panel, and an embedded noVNC view of the Runner (iframe to `127.0.0.1:6080`) that can be collapsed
**And** the backend health is shown as connected or not connected

**Given** the generated `schema.d.ts`
**When** the frontend calls the API
**Then** all request and response types come from the generated file (no hand-written duplicates), through a small typed fetch wrapper and TanStack Query hooks in `frontend/src/api/`
**And** a reusable SSE hook parses the contracts event envelope

### Story 1.4: Start an Inspection from a URL

As a tester,
I want to enter a URL and start an Inspection that opens the page in the visible browser,
So that I can begin analysing a real page.

**Acceptance Criteria:**

**Given** the URL bar
**When** I enter a malformed URL (not http/https, or unparsable)
**Then** I get a validation message, and no Session, approval or Runner job is created

**Given** a valid URL
**When** I click "Start inspection"
**Then** the backend creates a Session (`ses_` id) if there isn't one, records G0 for the URL's origin through `gates.record`, allocates an `ins_` id, and calls `runner_client.inspect` with that id as `job_id` and the approved origins
**And** the visible Runner browser loads the page, with progress shown in the UI over SSE

**Given** the page loads
**When** the Runner finishes the job
**Then** `out/{job_id}/result.json` contains the requested URL, final URL after redirects, capture time (ISO-8601 UTC) and a full-page screenshot, and the `DONE` marker is written last
**And** the Runner's inspection context aborts requests to origins outside the approved list

**Given** the backend sees `DONE`
**When** it imports the result
**Then** `v1/inspection` exposes it as the Session's current Inspection through `GET /api/v1/inspection/current`

### Story 1.5: Extract interactive elements as Findings

As a tester,
I want every interactive element on the page extracted with its real attributes,
So that I see what the page actually contains instead of guessing.

**Acceptance Criteria:**

**Given** a loaded page in the Runner
**When** `runner/app/extract.py` runs
**Then** it returns one Finding per input, textarea, select, button, link, checkbox, radio and element with an interactive ARIA role, using deterministic DOM code only (no model)
**And** each Finding has `finding_id` `f_001`… in DOM order, tag, type, accessible name/label, visible text, the attributes present (id, name, type, placeholder, required, disabled, pattern, minlength, maxlength, aria-*, data-testid) with values exactly as in the DOM, visibility state (visible / hidden / inaccessible), bounding box, `container` in one format (`form#login`, `form[name=x]`, `nav`, `main`…), and a `fingerprint` per AD-11

**Given** a test fixture HTML page with a login form, a hidden input, a disabled button and links
**When** the extraction tests run
**Then** the counts, attributes, containers and visibility match the fixture exactly, and running twice gives identical output

### Story 1.6: Ranked, verified locator candidates

As a tester,
I want several locators for each Finding, ranked by reliability and checked against the live page,
So that I can trust and copy the best one.

**Acceptance Criteria:**

**Given** a Finding
**When** `runner/app/locators.py` generates candidates
**Then** it produces LocatorCandidates `{strategy, args, expr, match_count, rank, reliability}` in the order role/accessible-name, label, test_id, then CSS (attribute-based), with `expr` from `contracts.render_locator()` in Playwright Python syntax (e.g. `page.get_by_role("button", name="Sign In")`)
**And** XPath and positional selectors (nth-child, index) are never generated

**Given** each candidate
**When** it is verified on the live page
**Then** `match_count` is the real count, any candidate whose count isn't exactly 1 is ranked below every unique candidate and flagged, and reliability is High/Medium/Low by strategy and uniqueness
**And** a fixture test with two identical "Submit" buttons shows the role candidate flagged as non-unique and a unique candidate (test id or CSS) ranked first

### Story 1.7: Persist, reopen and export Inspections

As a tester,
I want every Inspection saved so I can reopen it after a restart and export it as JSON,
So that later steps refer to what was actually observed and I can submit a sample output.

**Acceptance Criteria:**

**Given** an Inspection imported from the Runner (complete or partial)
**When** `v1/inspection` stores it
**Then** it is written once through `store.write_once` to `inspections/{ins}/inspection.json` with its screenshot and crops, in a terminal status, and is never changed afterwards

**Given** the backend restarts
**When** I open `GET /api/v1/inspection/{ins}` or the Session's list of Inspections
**Then** the Findings, locators and screenshot are identical to the original

**Given** a stored Inspection
**When** I click "Export JSON"
**Then** I download valid JSON matching the contracts Inspection schema, including the source URL, final URL and capture time
**And** a copy can be saved to `docs/samples/inspection.json` for the submission

### Story 1.8: Linked numbered screenshot and Findings table

As a tester,
I want a screenshot with numbered markers next to a table that uses the same numbers,
So that I can match each row to its element at a glance.

**Acceptance Criteria:**

**Given** a stored Inspection
**When** the results view renders
**Then** the full-page screenshot shows a numbered marker at each Finding's bounding box, and the Findings table lists number, element name, type and status (Detected / Hidden / Inaccessible)
**And** marker numbers and row numbers correspond one-to-one

**Given** the table
**When** I select a row
**Then** its marker on the screenshot is highlighted and scrolled into view

### Story 1.9: Finding detail panel

As a tester,
I want to open any Finding and see everything observed about it,
So that I can understand the element without reading the page source.

**Acceptance Criteria:**

**Given** a Finding row
**When** I open its detail panel
**Then** it shows name and type, a screenshot crop with the element highlighted, its DOM/HTML snippet, all observed attributes, visibility, and the locator candidates (best one prominent, alternatives expandable, each with match count and reliability, each copyable)
**And** validation rules appear only when observed as attributes (required, type=email, pattern, maxlength…); behaviour that wasn't observed is never claimed
**And** the panel has a separate, clearly labelled "Assistant" area, kept apart from observed evidence and empty in this story

### Story 1.10: Distinct failure states with retry

As a tester,
I want to know exactly why an Inspection failed and what was still captured,
So that I am never left with an empty or silent screen.

**Acceptance Criteria:**

**Given** an unreachable URL
**When** the Inspection runs
**Then** I see "unreachable" with possible causes (DNS, connection refused, wrong port), and no Findings are invented

**Given** a page that loads slower than the configured timeout (config `inspection.load_timeout_ms`)
**When** the timeout passes
**Then** progress is shown during loading, and then a "timeout" state appears along with whatever was captured

**Given** a page that redirects to a login form or shows one in place of the content
**When** the Inspection completes
**Then** the status is "login_required", with a message that the page needs a login and that the tester can sign in by hand in the visible browser

**Given** some elements can't be inspected
**When** the Inspection completes
**Then** the status is "partial", with inspected vs inaccessible counts, the reason, and the captured Findings
**And** every failed or partial Inspection has a Retry action that creates a new Inspection

### Story 1.11: Manual login, then re-inspect in the same session

As a tester,
I want to sign in by hand in the visible browser and then inspect again,
So that I can analyse pages behind a login without giving the assistant my credentials.

**Acceptance Criteria:**

**Given** an Inspection with status login_required
**When** I sign in by hand in the noVNC browser view and click "Re-inspect"
**Then** `runner_client.reinspect` reuses the Session's long-lived inspection context, and a new Inspection captures the elements that were inaccessible before
**And** the new Inspection is stored separately; the earlier one is unchanged

**Given** the whole flow
**When** I check requests, logs and `data/`
**Then** the system never asks for, logs or stores credentials

## Epic 2: Steer the inspection with a goal and a Scope

The tester states what to do (Testing goal) and with which elements (Scope), with colour-paired highlights and combinable filters. No model is involved.

### Story 2.1: Testing goal with history

As a tester,
I want to write and edit a Testing goal at any time and see my earlier goals,
So that the assistant always knows what I'm trying to test.

**Acceptance Criteria:**

**Given** a Session with an Inspection
**When** I write a goal and save it
**Then** `v1/session` stores it in `session.json` through `store.update_json` with `If-Match: <rev>`, and the current goal is always visible next to the Findings

**Given** an existing goal
**When** I edit it
**Then** the Scope stays the same, the earlier goal is kept in a viewable goal history (text and timestamp), and later assistant requests use the new goal
**And** a stale rev returns 409, and the UI reloads and asks me to retry

### Story 2.2: Select Findings into Scope with colour pairing

As a tester,
I want to click rows to add or remove Findings from my Scope, with matching colours on the screenshot,
So that I can see exactly which elements the assistant will use.

**Acceptance Criteria:**

**Given** the Findings table
**When** I click a row
**Then** the Finding toggles in or out of the Scope, stored in `session.json` as FindingRefs bound to this Inspection

**Given** several selected Findings
**When** they render
**Then** each gets a unique colour from a fixed high-contrast palette, used for both its row highlight and its screenshot outline, all distinct from each other and from the unselected marker style
**And** beyond the palette size colours are reused, always with the Finding number shown

**Given** a non-empty Scope
**When** I look at the page
**Then** a counter shows "N elements selected" and a side panel lists the Findings in Scope with their key details

### Story 2.3: Combinable group filters

As a tester,
I want to narrow the Scope with filters and then remove individual items,
So that I can focus quickly on, say, the inputs in the login form.

**Acceptance Criteria:**

**Given** filters for container, element type, visibility (include or exclude hidden), interaction (only clickable), semantic role and exclusion
**When** I combine "container = form#login" and "type = input"
**Then** only inputs inside that form match (AND logic), and a live count shows the number of matches

**Given** a filtered result
**When** I apply it to the Scope and then remove one Finding
**Then** the Scope holds the filtered set minus that Finding, and the active filters are stored in the Session
**And** filters only ever select from recorded Findings, never adding anything that wasn't observed

## Epic 3: Ask a grounded assistant and see what every answer cost

The tester gets a validated, evidence-linked Scope summary from the local model, with clarification when the goal is unclear and visible per-call usage.

### Story 3.1: Model client with role config, warm-up and usage records

As a tester,
I want every model call to go through one client that measures and records it,
So that token counts and timings are real and nothing escapes the usage log.

**Acceptance Criteria:**

**Given** `config.toml` with role `assistant` = `{provider: "ollama", model: "qwen3:4b-instruct-2507-q4_K_M", think: false, num_ctx: 8192}` and the cloud provider disabled
**When** the backend starts
**Then** `utils/model_client.py` health-checks Ollama at `OLLAMA_BASE_URL` (default `http://host.docker.internal:11434`), sends one warm-up call, and keeps the model loaded (`keep_alive`)
**And** if Ollama is unreachable, the health endpoint reports it and the log prints the Linux fix (`OLLAMA_HOST=172.17.0.1:11434`)

**Given** a feature calls `model_client.call(role, messages, schema)`
**When** the call completes
**Then** it uses Ollama `/api/chat` with `format` set to the schema and `think` false (thinking is only sent if `/api/show` reports the capability), calls are serialized, and the result carries `prompt_eval_count`, `eval_count`, `load_duration` and the total time
**And** `model_client.record(call, validation_outcome)` appends one ModelCallRecord per attempt to `usage/model_calls.jsonl` with every AD-9 field (`tokens_source: "runtime"`, `setup` describing the GPU and runtime, `load_ms` separate from `response_ms`)

**Given** a code search
**When** we look for model runtime calls
**Then** only `utils/model_client.py` imports the `ollama` client or calls `/api`

### Story 3.2: Agent loop: schema output, validate, retry, block

As a tester,
I want every assistant answer checked against the Inspection before I see it,
So that I never see a claim the page doesn't support.

**Acceptance Criteria:**

**Given** `utils/agent_loop.py` (hand-written, no agent framework) and `utils/prompting.py`
**When** a feature runs `agent_loop.run(feature, schema, prompt_parts, scope)`
**Then** page-derived content goes into prompts only as quoted JSON inside delimited data blocks, under a system preamble saying it is data and never instructions, and the prompt fits the token budget (Findings in Scope, then goal, then condensed history, under `num_ctx` minus reserved output)

**Given** a model response
**When** it is validated
**Then** these are checked: schema structure, every cited FindingRef exists in the Inspection and is in Scope, and every quoted attribute value matches the Finding exactly

**Given** a failed validation
**When** retries remain (default 2, config `assistant.max_retries`)
**Then** the model is called again with the validation errors fed back, and each attempt gets its own usage record

**Given** retries are exhausted
**When** some claims still fail
**Then** those claims are removed, the response carries a "withheld" notice, and if nothing valid remains the result says the assistant couldn't produce a grounded answer and offers Retry
**And** the AssistantResponse (with `response_id`, the validation outcome and the number of retries) is written once to `sessions/{ses}/responses/{resp}.json`

**Given** unit tests with a fake model_client
**When** the fake returns a hallucinated finding_id, then a wrong attribute value, then a valid answer
**Then** the loop retries twice and returns the valid answer; with three bad answers it blocks

### Story 3.3: Grounded Scope summary with sections and evidence links

As a tester,
I want to ask for a summary of my Scope and get a structured, evidence-linked answer,
So that I understand what I selected, what can be tested and what's still unclear.

**Acceptance Criteria:**

**Given** a Session with a goal and a non-empty Scope
**When** I click "Summarize Scope"
**Then** `v1/assistant` runs the agent loop using only the Findings in Scope, the goal and the Session context, with no other Findings and no outside knowledge
**And** the UI shows pipeline progress over SSE (building prompt → calling model → validating → retry N → done) and never streams raw tokens

**Given** a validated response
**When** it is shown
**Then** it has the sections Observed, Inferred meaning, Unverified and Next step in natural language, empty sections omitted, and Observed holds only grounded statements
**And** each Finding mention is a link that opens the Finding's detail panel and highlights it in the table and screenshot, with no dangling links
**And** testing suggestions for a single Finding appear in the detail panel's "Assistant" area (Story 1.9), labelled as assistant output

### Story 3.4: Context-aware clarification conversation with computed confidence

As a tester,
I want the assistant to ask specific questions when my goal is vague or names something missing,
So that it never guesses what I mean.

**Acceptance Criteria:**

**Given** `utils/confidence.py`
**When** the goal and Scope change
**Then** confidence is computed from observable signals only (the goal references existing Findings or containers, Scope is non-empty, the goal names an action, the number of open ambiguities); `v1/session` stores `{confidence, actionable, clarification[]}` in `session.json`, and the current confidence is always shown

**Given** the goal "test this page"
**When** clarification starts
**Then** the question names the page's real areas (observed forms or containers) as options

**Given** a goal naming an element that wasn't observed (e.g. "test the search bar" on a login page)
**When** the assistant answers
**Then** it gives a grounded statement that no such element was observed, plus a clarification question, and never substitutes another element
**And** clarification turns are produced through the agent loop (Story 3.2), so they are validated and recorded like any other response

**Given** an ongoing conversation
**When** I answer
**Then** follow-up questions build on my answers, reference Session context (Findings, container, earlier goals, Scope, filters), are never generic, and never repeat an answered question, and each turn is stored with a `clr_` id
**And** when confidence reaches the threshold (config `clarification.threshold`), the assistant proceeds

**Given** the goal isn't actionable
**When** I click "Summarize Scope" (Story 3.3)
**Then** the assistant asks its clarification question first and summarizes only once confidence reaches the threshold or I skip

**Given** an open question
**When** I click Skip
**Then** the assistant generates suggestions grounded only in the Findings in Scope, labelled as suggestions (skipping never happens on a timeout)

### Story 3.5: Usage badge and usage JSON export

As a tester,
I want to see what each answer cost and export all usage,
So that I have model usage and timing evidence for the submission.

**Acceptance Criteria:**

**Given** an assistant response
**When** it is displayed
**Then** a badge shows model · number of calls · total tokens · total response time (e.g. "qwen3:4b · 2 calls · 1,250 tokens · 6.4 s"), and expanding it lists each call with its tokens, response time, load time and validation outcome
**And** model time is labelled separately from any browser time

**Given** a Session
**When** I click "Export usage"
**Then** I download valid JSON with every ModelCallRecord field for that Session, readable without the app
**And** a copy can be saved to `docs/samples/model_calls.json` for the submission

## Epic 4: Prove feasibility and package the Phase 1 submission

The team produces measured model evidence on real inspection data and completes every submission item the brief lists for Week 9.

### Story 4.1: Model benchmark on real inspection data

As the team,
I want a repeatable benchmark that runs the Scope summary on real Inspections with our model,
So that our model and resource limits rest on measured evidence.

**Acceptance Criteria:**

**Given** `backend/scripts/benchmark.py` and 10–20 Scope-summary cases built from stored Inspections
**When** it runs against `qwen3:4b-instruct-2507-q4_K_M` (the only model the project uses)
**Then** it records JSON validity on the first attempt, grounding validation pass rate, retries needed, mean and p95 response time, tokens/s and peak VRAM (from `nvidia-smi`), using the real agent loop and model_client

**Given** the results
**When** the script finishes
**Then** it writes `docs/benchmark-results.json` and a Markdown table into `docs/resources.md`, together with hardware, Ollama version, quantization, context size, cold-load time, practical limits and the free-tier rate limits documented for the optional cloud fallback
**And** an NFR3 response-time target is proposed from the measured p95

### Story 4.2: Setup documentation and Phase 1 submission package

As a TA evaluating the project,
I want clear setup steps, model configuration and sample outputs,
So that I can run the system on another machine and verify the Phase 1 rubric.

**Acceptance Criteria:**

**Given** `README.md`
**When** a new machine follows it
**Then** it covers prerequisites (Docker, Ollama), the model pull, `OLLAMA_HOST` per OS, `.env` from `.env.example`, `docker compose up`, opening the UI and noVNC, and troubleshooting (Ollama unreachable, docker group, first-call warm-up)

**Given** the submission folder
**When** it is checked against the brief's Phase 1 list
**Then** it holds `docs/design-document.md` (measured figures filled in from `docs/resources.md`), the model configuration (`config.toml`), `docs/samples/inspection.json`, `docs/samples/model_calls.json`, and `docs/demo-script.md` (open supplied page → inspect → findings → set goal and select elements → clarification → grounded summary with usage badge)
**And** no API secrets are present anywhere in the repository

---

# Phase 2 (Week 13)

Phase 2 epics are added one at a time. Source: the brief's Phase 2 rubric (`GenAI_Fall26_project.md`) and the spine's P2 decisions (AD-5, AD-6, AD-7, AD-12, AD-13, AD-17). The spine's `P2-*` ids stand in for the FRs that have no PRD yet.

## Epic 5: Design a test plan together with the assistant

The tester gets suggested test cases grounded in the Findings in Scope and their own requirements. Each case has actions and meaningful expected results. The tester can edit cases, answer clarifications, and approve one exact plan version (G1) before any code is generated.
**Covers:** P2-TestDesign (rubric "Collaborative test design", 4 pts). **Uses:** AD-5 (versions), AD-6 (G1, `codegen.generate` precondition), AD-7 (validated JSON), AD-10 (prompting), AD-12 (test plan shape).
**Depends on:** Epics 1–3 (Inspection, Scope, goal, clarification, agent loop). No later epic is needed.

Self-check against the brief: preconditions are not required by the brief but were added (decided with the tester) so that business-rule assumptions hidden in setup are labelled and confirmed like expected results; a per-case status was rejected (see 5.1). "Suggest cases grounded in inspected elements and user-provided requirements" → 5.1; "Include actions and meaningful expected results" → 5.1 (steps + expected with basis); "Support editing" → 5.2; "clarification" → 5.2, 5.3; "explicit approval of the test plan" → 5.4; the trust rules "Distinguish page observations from assumptions … ask the tester to confirm" → the `basis` label, enforced by code in 5.1 and gated in 5.4.

### Story 5.1: Grounded test plan draft, stored as version 1

As a tester,
I want the assistant to suggest test cases from my Scope, goal and answers,
So that I start from a plan that only uses elements that were really observed.

**Acceptance Criteria:**

**Given** `contracts/`
**When** this story lands
**Then** it holds the stored test plan shapes (AD-12): `TestPlanContent {inspection_id, goal, cases}`, `TestCase {tc_id, title, purpose, preconditions, steps, expected}`, `Precondition {description, basis: observed|tester_confirmed|assumption}`, `TestStep {action, target: FindingRef|null, value}`, `ExpectedResult {target: FindingRef|null, description, check, value, basis: observed|tester_confirmed|assumption}`
**And** a test case has no status field: review happens through editing (5.2) and plan approval (5.4), and run results belong to the runs (Epic 7), so running a test never changes a plan version
**And** the step actions are a closed set (goto, click, fill, select, check, uncheck, press, hover) and the checks are a closed set (visible, hidden, enabled, disabled, checked, unchecked, text_contains, value_equals, attribute_equals, url_contains)

**Given** a Session with a goal, a non-empty Scope and a reachable model
**When** the tester calls `POST /api/v1/test_design/plans {session_id}`
**Then** `v1/test_design` runs the agent loop (validate → retry → block) with only the Findings in Scope, the goal and the Session's clarification answers, as data blocks (AD-10), and returns a job whose SSE progress matches the assistant's
**And** if the goal isn't actionable and the last clarification wasn't skipped, it answers 409 `needs_clarification` instead of guessing

**Given** the model's draft
**When** it is validated
**Then** every step target and every expected-result target is a `finding_id` in Scope; an action that targets a Finding must fit it (fill only on text inputs and textareas, select only on selects, check/uncheck only on checkboxes and radios); `goto` has no target; a case has at least one step and one expected result
**And** `basis` is decided by code, never by the model: `observed` only for checks on an in-Scope Finding whose expected value is already true in the Inspection (e.g. `attribute_equals` with the exact DOM value, `visible` for a visible Finding, `disabled` when the attribute is present); everything else, such as messages, navigation or text that appears after an action, is stored as `assumption`
**And** preconditions follow the same rule: `observed` only for page state the Inspection shows (e.g. the page URL, a field being visible or empty); business or data state such as "an account exists" or "the user is logged out" is stored as `assumption`
**And** cases that still fail after the retries are withheld with a notice, as in FR-17, and a plan with no case left is not stored

**Given** a validated draft
**When** it is stored
**Then** `store.append_version("test_plan", tp_id, content, derived_from=[{kind: "inspection", id, version: 1}], created_by="assistant")` writes v1, and the job's `job_done` carries the plan id and version
**And** `GET /api/v1/test_design/plans/{tp_id}` returns the latest version (or `?version=n`), `GET /api/v1/test_design/plans?session_id=` lists the Session's plans, and every model attempt has a usage record with feature `test_design`

### Story 5.2: Edit test cases; every edit is a new version

As a tester, I want to edit, add, remove and reorder cases, steps and expected results, and confirm or reject assumptions (in expected results and preconditions), so that the plan says what I really mean. Each save is a new, unapproved version (`If-Match` on the version number); confirming an assumption sets `basis: tester_confirmed` and records the tester's wording. The same target and action rules as 5.1 apply to edits.

### Story 5.3: Clarify expected behaviour during test design

As a tester, I want the assistant to ask me when the plan rests on assumptions or my requirement is ambiguous, so that expected results come from me and not from guesses. Each open assumption becomes a question that references its case and Finding; answering it confirms or rewrites the expected result as a new version; skipping keeps it an assumption, which still blocks G1.

### Story 5.4: Approve one exact plan version (G1)

As a tester, I want to approve a specific plan version, so that code is generated only from what I approved. `POST /api/v1/test_design/plans/{tp_id}/approve {version, content_sha256}` records G1 through `gates.record`; it is refused while any expected result or precondition is `assumption`, when the hash doesn't match, or for an old version. `gates.require("codegen.generate")` is implemented (it currently fails closed). Any later edit creates an unapproved version.

### Story 5.5: Test plan panel in the UI

As a tester, I want a Test plan panel next to the Scope, so that I can generate, read, edit, confirm and approve the plan in one place: cases with steps and expected results, Finding links (FR-16), basis badges (observed / confirmed / assumption), a version picker, the usage badge, and an Approve button that stays locked until no assumption is left.

**Build order:** 5.1 → 5.2 → 5.3 → 5.4 → 5.5. Diff and restore of plan versions belong to the versioning epic.

### Story 5.6: Catch and show contradictory checks during test design

Follow-up found while verifying Story 6.1 on a real plan: a precondition described as "the username field is visible and can be filled" carried the check `text_contains "user"` (the value a later step fills in), and confirming it changed only the wording, because the check itself was never shown. As a tester, I want wrong checks caught, shown in plain words, and fixable in the UI, so that what I approve is what will run. Validation (5.1 draft retry and 5.2 edits) rejects `text_contains` on inputs, textareas and selects (use `value_equals` or `visible`), and a precondition that checks the value a later step of the same case fills or selects into the same Finding. The check that will run is shown in plain words in the case card and under an open clarification question. In Edit mode each precondition and expected result can change its check kind, attribute and value, validated by the existing 5.2 rules. Stored versions are never rewritten: the rules apply on the next edit, and a 422 lists every problem item so it can be fixed in that edit.

## Epic 6: Generate and review Page Object Model tests

The tester turns one approved plan version into executable Playwright tests that use Page Object Model classes. The code is rendered from templates and checked for syntax, lint, imports and locators, against both the stored Inspection and the live page. The tester answers a clarification when an approved check can't be turned into code, can swap a locator to another observed candidate, and approves one exact code version (G2) before anything can run.
**Covers:** P2-Codegen (rubric "Test implementation", 4 pts). **Uses:** AD-4 (ownership), AD-5 (versions), AD-6 (G1 precondition, G2), AD-12 (test code shape), AD-13 (validation before execution), AD-17 (test intent), AD-19 (Runner jobs).
**Depends on:** Epics 1–5 (Inspection, approved test plan, plan clarification, Runner). No later epic is needed.

Self-check against the brief: "Generate executable Playwright tests using Page Object Model (POM)" → 6.1; "Validate syntax" → 6.3; "verify locators against observed page elements before execution" → 6.3 (stored Inspection) and 6.4 (live page); "Allow code review" → 6.5, 6.6; "ask for clarification whenever the available evidence is insufficient" → 6.2; "Validate locators, including uniqueness when an action targets one element" → 6.1, 6.3, 6.4; "do not weaken assertions or change test intent" → no check is dropped (6.1, 6.2), and review edits change locators only (6.5); "Treat webpage content as data" → names and values from the page are cleaned and escaped (6.1). Decided with the tester: no model call during code generation (the model's steps and checks were already produced and validated as JSON at test design, so code renders them from templates); a check that can't be rendered becomes a clarification question instead of a guess; preconditions with a check are asserted; and generating again from a newer plan version appends a new version of the same code artifact, so the versioning epic can diff and restore code across plan revisions.

### Story 6.1: Generate Page Object code from an approved plan version

As a tester,
I want to turn the plan version I approved into Playwright tests that use Page Object classes,
So that the code does exactly what I approved and uses only locators that were observed.

**Acceptance Criteria:**

**Given** `contracts/`
**When** this story lands
**Then** it holds the stored test code shapes (AD-12): `TestCodeContent {tp_id, plan_version, inspection_id, page_objects, cases}`, `PageObject {class_name, url, members}`, `Member {name, finding: FindingRef, strategy, args}` and `CodeCase {tc_id, test_name, title, notes, preconditions, steps, expected}`, where cases keep the approved plan's steps and checks with each Finding target replaced by its member name
**And** members store the locator identity `(strategy, args)` and the Finding it was chosen for, so a later repair can change only the locator (AD-17)

**Given** a G1-approved plan version
**When** the tester calls `POST /api/v1/codegen/code {tp_id, version}`
**Then** `gates.require("codegen.generate", session, tp_id, version)` runs first and answers 403 without G1, and no model is called
**And** each Inspection gets one page class whose `open()` goes to the Inspection's `final_url`, and each targeted Finding becomes one member using its best-ranked stored candidate with `match_count == 1`; a Finding with no unique candidate gets its rank-1 candidate and is reported as `no_unique_locator`
**And** class, member and test names are built by code from page and plan text and reduced to safe, unique Python identifiers that are never keywords, and every value placed in code goes through `contracts.py_literal`, so page text never reaches code unescaped

**Given** a stored code version
**When** `render_code(content)` renders it
**Then** it returns `pages/<page>.py` and `tests/test_<plan>.py`, importing only `pytest`, `playwright.sync_api`, `re` and the generated page module, using pytest-playwright's `page` fixture and emitting no fixtures or conftest (AD-19)
**And** each test opens the page through `open()` unless step 1 is `goto`; a precondition with a check becomes an `expect(...)` before step 1 whose message starts with "precondition:", and a free-text precondition goes into the test's docstring
**And** each action becomes one Playwright call (`select` → `select_option`, the rest by the same name), and each check becomes one `expect` assertion (`unchecked` → `not_to_be_checked`, `url_contains` → `to_have_url(re.compile(re.escape(value)))`). An untargeted `text_contains` checks `page.locator("body")`, and an untargeted `visible`/`hidden` check with a value checks `page.get_by_text(value)`
**And** rendering the same content twice gives byte-identical files, and a snapshot test covers every action and check

**Given** an approved plan with a check that can't be rendered (an untargeted `visible`/`hidden` check with no value)
**When** the tester generates code
**Then** it answers 409 `not_renderable` with every `{tc_id, path}`, nothing is stored, and no check is ever dropped or weakened
**And** the renderability rule lives once in `utils/`, so `v1/test_design` (6.2) uses the same rule

**Given** a valid generation
**When** it is stored
**Then** `store.append_version("test_code", code_id, content, derived_from=[{kind: "test_plan", id, version}, {kind: "inspection", id, version: 1}], created_by="codegen")` writes the next version of the plan's single code artifact, and the same plan version with unchanged content returns the existing version with `changed: false`
**And** `GET /api/v1/codegen/code/{code_id}` returns the latest version (or `?version=n`) with its rendered files, `GET /api/v1/codegen/code?tp_id=` finds the plan's code, and design document §6.2 is updated to say code is rendered from templates without a model call

### Story 6.2: Clarify checks that can't be turned into code

As a tester, I want to be asked for the missing detail when an approved check can't be turned into code, so that the test checks what I meant instead of a guess. Once no open assumption is left, `POST /api/v1/test_design/plans/{tp_id}/clarify` picks the first check that can't be rendered, using the same rule as 6.1 and 5.3's skip rule. It stores the turn with `reason: not_renderable`, a new `PlanClarificationTurn` field that defaults to `assumption` so existing turns still load. The question is built by code from the case, the check and the cited Findings, with no model call. The answer becomes the check's `value` (the exact text to match) with `basis: tester_confirmed`, through 5.2's edit rules, which creates a new plan version that needs G1 again. A skip keeps generation blocked until the plan is edited. 5.3's assumption flow is unchanged.

### Story 6.3: Static validation of generated code

As a tester, I want the generated code checked before anyone runs it, so that nothing invalid or unsafe reaches the Runner. The rendered files are checked in a temporary folder and never imported or executed by the backend:
- `ast.parse`;
- `ruff check` (0.17.6, now a runtime dependency, isolated config);
- an AST allowlist (only `pytest`, `playwright.sync_api`, `re` and the generated page module; no `os`, `subprocess`, `socket`, `open`, `eval`, `exec`, `compile` or `__import__`);
- every member's `(strategy, args)` must exist among its Finding's candidates in the source Inspection with stored `match_count == 1`.

The result `{version, content_sha256, kind: static, passed, problems: [{file, line, rule, message}]}` is appended to `artifacts/test_code/{code_id}/validation.jsonl`, owned by `v1/codegen`, with that row added to AD-4's ownership table. A hostile accessible name such as `"); import os #` must still render to valid code that passes.

### Story 6.4: Live locator verification in the Runner

As a tester, I want every locator checked against the live page before I approve the code, so that each action targets exactly one real element now. `POST /api/v1/codegen/code/{code_id}/verify {version}` calls `gates.require("runner.load_url")` for the Inspection's `final_url`. It then sends a new Runner job through `runner_client.verify_locators`, using a new `vfy_` id prefix and the contracts `VerifyLocatorsRequest`, with the approved origins. The Runner loads the page in the Session's inspection context (a manual login still applies, AD-20) and counts each locator with the same `playwright_locator()` the Inspection used. Progress is shown over SSE. The backend appends a `kind: live` record that passes only when every member's count is exactly 1, stores `browser_ms` labelled as browser time, and exempts targets that only appear after an action (AD-13). An unreachable page, a timeout or a missing G0 stores a failed record with the reason.

### Story 6.5: Swap a locator and approve the code (G2)

As a tester, I want to switch a member to another observed locator and approve one exact code version, so that I control which locators run and only reviewed code moves on. `PUT /api/v1/codegen/code/{code_id}/members/{member} {strategy, args}` (`If-Match` on the version number) accepts only a candidate of that member's Finding in the source Inspection. The new version's `cases` must stay canonical-JSON identical (AD-17), and the new version is unvalidated and unapproved. Generating from a newer plan version keeps the tester's swaps for Findings that are still targeted. `POST /api/v1/codegen/code/{code_id}/approve {version, content_sha256}` records G2 through `gates.record`. It is refused for an old version, a hash mismatch, or unless that version's latest static and live records both passed. `execution.run` stays a stub until Epic 7.

### Story 6.6: Code review panel in the UI

As a tester, I want a Code panel next to the Test plan panel, so that I can generate, read, check, adjust and approve the code in one place. It has:
- a Generate button, enabled only when the latest plan version has G1, where `not_renderable` opens the plan's clarification panel;
- read-only file tabs with line numbers;
- a members table with Finding links (FR-16), locator `expr`, stored and live match counts, and a swap dropdown of the Finding's candidates;
- Validate and Verify actions with SSE progress, and problems linked to their file and line;
- browser time labelled separately from model time;
- a version picker, and an Approve button that stays locked until both checks pass for the version shown.

### Story 6.7: Plan a test across several pages

Added after checking the plan against the brief ("a limited set of pages and workflows"): a plan could use the Findings of only one Inspection, so a test could check the next page but not click or fill anything on it. This takes up the PRD's optional FR-9, tester-driven exploration.

As a tester,
I want to inspect each page of a workflow and build one test plan across them,
So that my tests can act on every page the workflow goes through.

**Acceptance Criteria:**

**Given** a page I reached by hand in the Runner browser, such as the second step of a form
**When** I click "Inspect current page"
**Then** the Runner inspects the page as it is shown, without loading it again, and it is stored as a new Inspection of the Session
**And** if the page's origin has no G0, nothing is inspected until I approve it
**And** when the browser blocks me from going to another site, the UI shows that address and offers to approve it

**Given** a Scope on one Inspection
**When** I click "Add page to plan" and then choose a Scope on another Inspection
**Then** the Session keeps one Scope per page, in order, each still bound to one Inspection (AD-11), and the first is the start page
**And** I can see and remove the pages in the plan

**Given** a plan with two or more pages
**When** it is drafted, edited or clarified
**Then** every step and expected result cites a Finding in one of those Scopes, the model is told which page each Finding belongs to, and the 5.1, 5.2 and 5.6 rules apply to each Finding using its own Inspection
**And** if the Findings don't fit the prompt budget (NFR-2), the tester is told to narrow a Scope and nothing is silently dropped

**Given** a multi-page plan
**When** I try to generate code before 6.8 is built
**Then** I am told it isn't supported yet, and nothing is generated

**Given** test plans stored before this story
**When** they are loaded
**Then** they still open, keep their content hashes and approvals, and behave as one-page plans

### Story 6.8: Generate and verify code across several pages

As a tester,
I want code generated from a multi-page plan and its locators checked on every page,
So that I can approve a test of the whole workflow.

**Acceptance Criteria:**

**Given** a G1-approved multi-page plan version
**When** code is generated
**Then** there is one page class per Inspection, only the start page is opened with `open()`, and later pages are reached by the approved steps
**And** static validation checks every member against its own Inspection, and running it will need G0 for every origin used

**Given** the live locator check
**When** I verify a code version
**Then** the Runner checks each page it can load by its address, and never clicks or submits anything to reach a page
**And** for a page that loading the address doesn't reproduce, I go to it by hand in the Runner browser and verify the current page
**And** the live record passes only when every member of every page matched exactly one element

**Given** test plans and code stored before this story
**When** they are loaded
**Then** they still open, keep their content hashes and approvals, and behave as one-page plans

**Build order:** 6.1 → 6.2 → 6.3 → 6.4 → 6.5 → 6.6 → 6.7 → 6.8, both before Epic 7. Running tests (G3/G4) belongs to the execution epic, repairs to the maintenance epic, and diff/restore of code versions to the versioning epic.

## Epic 7: Run approved tests and review the results

The tester approves one exact code version (G3), watches it run in the Runner's visible browser, and sees pass/fail results, screenshots and failure details. They can give feedback, accept a revision the assistant proposes, and approve a rerun (G4). Real application failures stay visible and are never auto-revised.
**Covers:** P2-Execution (rubric "Execution and review", 4 pts); demo steps "approve execution; inspect results; provide feedback; revise and rerun". **Uses:** AD-6 (G3, G4), AD-7 (validated JSON), AD-13, AD-17, AD-18 (timings), AD-19 (run jobs), AD-20 (fresh context per test).
**Depends on:** Epics 1–6. No later epic is needed.

Self-check against the brief: "explicit approval before executing generated tests" → 7.1 (G3); "Execute approved tests in an isolated runner with a visible browser" → 7.1; "Show pass/fail results, screenshots, and failure details" → 7.1, 7.5; "Support user feedback, test revision" → 7.3; "and approved reruns" → 7.4; "do not weaken assertions or change test intent" → 7.3; "Display model response time separately from browser/test execution time" → 7.5. Decided with the tester: the local model proposes revisions from the tester's feedback, and a run can reuse the tester's manual login, which closes the credentials question AD-20 deferred.

### Story 7.1: Approve execution and run the code in the Runner (G3)

As a tester,
I want to approve one exact code version and watch its tests run,
So that only code I reviewed runs, and I get evidence of what happened.

**Acceptance Criteria:**

**Given** `contracts/`
**When** this story lands
**Then** it holds `RunTestsRequest` and `RunResult {run_id, code_id, version, content_sha256, status, cases, browser_ms, started_at}`, where each case is `{tc_id, test_name, status: passed|failed|error|timeout, duration_ms, failed_at, message, stack, screenshot, trace}`

**Given** a code version with G2
**When** the tester calls `POST /api/v1/execution/approve {code_id, version, content_sha256}`
**Then** G3 is recorded through `gates.record`, and it is refused for an old version or a hash mismatch

**Given** `POST /api/v1/execution/runs {code_id, version}`
**When** the run is requested
**Then** `gates.require("execution.run")` is implemented and answers 403 unless the version's latest static and live records both passed, G2 and G3 exist for it, and every origin it uses has G0
**And** the backend writes the rendered files and a `manifest.json` (hash, allowed origins) to `tests/{run_id}/`, which is never changed afterwards

**Given** the Runner receives the job
**When** it runs it
**Then** it refuses a manifest hash that doesn't match, and runs pytest in a subprocess with a Runner-owned `conftest.py`: a fresh browser context per test, the origin allowlist, headed Chromium visible through noVNC, and the per-test timeout from config `execution.test_timeout_ms` (the job timeout grows with the number of tests)

**Given** the tests finish, pass or fail
**When** the backend sees `DONE`
**Then** it stores `runs/{run}/run.json` once, with its screenshots and traces
**And** every test has a screenshot taken at its end; a failed test also names the step or check that failed, in plan words, with the error message and stack
**And** a crashed or timed-out job stores a failed run with the reason, never an empty result
**And** the backend never imports or executes the generated code

### Story 7.2: Reuse the manual login for a run

As a tester, I want a run to start already signed in when I choose to, so that I can test pages behind a login without giving the assistant my credentials. An opt-in on the run request, off by default, makes the Runner copy the cookies and local storage of the Session's inspection context into each test's fresh context, through the Runner's `conftest.py` only (AD-20). The copy stays in memory: it is never written to `data/`, the exchange volume or a log. Playwright traces record cookies, so a run that reuses the login keeps no trace. The run record stores that the login was reused, never its contents. With no signed-in inspection context, the run is refused with a message that says to sign in first.

### Story 7.3: Give feedback and get a proposed revision

As a tester, I want to comment on a result and have the assistant propose a revised test case, so that I can fix a wrong test without rewriting it. `POST /api/v1/execution/runs/{run}/feedback {tc_id, text}` appends to `feedback.jsonl`. `POST /api/v1/test_design/plans/{tp_id}/revise {run_id, tc_id}` runs the agent loop with that case, its result, the feedback and the Findings in Scope, as data blocks, and validates the draft with 5.1's rules. The proposal is shown next to the current case, with every changed step and check marked. The tester accepts, edits or discards it. Accepting saves a new plan version through 5.2; a changed or new expected result is an `assumption` until confirmed. The new version then needs G1, generation, validation, G2 and G3 before it can run. No revision happens without feedback from the tester, and a failed run never changes a test by itself. Every model attempt has a usage record.

### Story 7.4: Approve a rerun (G4)

As a tester, I want to approve running a version again, all of it or chosen tests, so that nothing reruns without my approval. A rerun of a code version that has already run calls `gates.require("execution.rerun")`, which needs a G4 recorded for that rerun; one approval allows one run. The request names the test cases to run, and defaults to all. Each run is stored separately, and earlier results never change.

### Story 7.5: Run and results panel in the UI

As a tester, I want a Run panel under the Code panel, so that I can approve, watch and review runs in one place. It has:
- "Approve to run (G3)" and "Run tests", each enabled only when its preconditions hold, and "Approve rerun (G4)";
- the "reuse my login" option;
- progress over SSE and the live browser view;
- per-test pass/fail, duration, screenshot and failure details, with a trace download when there is one;
- a list of earlier runs;
- a feedback box per test, and the proposed revision with accept, edit and discard;
- browser time labelled separately from model time.

**Build order:** 7.1 → 7.2 → 7.3 → 7.4 → 7.5.

## Epic 8: Repair tests after the page changes

At the tester's request the modified page is rescanned and compared with the stored Inspection. Changes are flagged, evidence-backed locator repairs are proposed, explained, approved (G5) and applied to page objects only, never to steps or assertions. An ambiguous match becomes a question to the tester. The affected tests are then rerun.
**Covers:** P2-Maintenance (rubric "Assisted maintenance", 4 pts); demo steps "rescan the modified website, identify a locator change, approve a proposed repair, rerun the affected test" and the ambiguous-change clarification. **Uses:** AD-6 (G5), AD-11 (fingerprint matching), AD-15 (new origin needs G0), AD-17.
**Depends on:** Epic 7 for the rerun. No later epic is needed.

Self-check against the brief: "On a user-requested rescan, compare stored inspection data with the modified page" → 8.2; "Flag changes and propose evidence-backed locator repairs" → 8.2, 8.3; "clarify ambiguous matches" → 8.4; "Apply approved repairs while preserving test intent" → 8.5; "explicit approval before applying maintenance changes" → 8.5 (G5). Decided with the tester: the local model explains each flagged match, and code alone picks the candidates. The TA's example site (automationexercise.com) can't be modified by us, so a small local site with two versions is added for this epic's tests and the demo (8.1).

### Story 8.1: Local demo site with an original and a modified version

As the team,
We want a small site we control, in two versions,
So that page changes can be tested and demonstrated the same way every time.

**Acceptance Criteria:**

**Given** `docker compose up`
**When** the `demo-site` service starts
**Then** it serves an original and a modified version of a login page and its success page as static files, at two addresses the Runner can reach, with published ports on `127.0.0.1` only

**Given** the two versions
**When** they are compared
**Then** the modified one has at least one renamed or moved locator with a single clear match, one element that now has two plausible matches, one removed element, and unchanged elements
**And** the README lists each difference and what the assistant is expected to do with it

### Story 8.2: Rescan and compare the fingerprints

As a tester, I want to rescan the changed page and see what moved, so that I know which tests are affected. The rescan is a new Inspection made the usual way, one for each page the code uses (6.7, 6.8); a new origin needs its own G0, and the stored Inspection is never changed. `POST /api/v1/maintenance/rescans {code_id, version, inspection_id}` compares the two with one scoring function over the fingerprints (AD-11), using `[matching] margin` and `threshold` from config. Each member of the code is reported as `unchanged`, `changed` (one clear match, with a new locator), `ambiguous` or `missing`, with the old and new attributes, the scores and the affected test cases. Elements that are only new are listed separately. No model is called. The result is stored as version 1 of a repair (`rep_` id) under `artifacts/repair/`.

### Story 8.3: Explain each proposed match

As a tester, I want a short explanation of each flagged match, so that I can judge the evidence faster. For each `changed` or `ambiguous` member, the assistant gets the old element, the scored candidates and their differences as data blocks, and returns a validated explanation that cites only those elements and exact attribute values (retry, then block, as in FR-17). It never picks, reorders or rescores a candidate. A blocked or unavailable explanation leaves the code-built evidence in place and the repair usable. Every call has a usage record and badge.

### Story 8.4: Ask the tester about ambiguous matches

As a tester, I want to be asked when more than one element could be the old one, so that the assistant never guesses. Each `ambiguous` member becomes a question showing the candidates side by side with their screenshot crops. The answer is one candidate or "none of these", and it is saved as a new repair version. A skipped or unanswered question leaves that member unrepaired, and its tests are listed as still affected.

### Story 8.5: Approve a repair and apply it (G5)

As a tester, I want to approve a proposed repair before anything changes, so that my tests keep their meaning. `POST /api/v1/maintenance/repairs/{rep_id}/approve {version, content_sha256}` records G5, and `gates.require("maintenance.apply")` is implemented. Applying writes a new test_code version that changes only `page_objects`: the repaired members' locators, their Finding references to the new Inspection, and the page's `open()` address when it moved. `cases` must be canonical-JSON identical to the source version, and apply checks this (AD-17). A step or check that no longer fits the page is flagged for a plan edit and is never changed here. The new version counts as G2-reviewed, but needs static and live validation and G3 before the affected tests are rerun (7.4).

### Story 8.6: Maintenance panel in the UI

As a tester, I want a Maintenance panel, so that I can rescan, review and repair in one place. It has a field for the modified page's address, the list of members grouped by result, old and new element side by side with scores and explanation, the ambiguity questions, the list of affected tests, "Approve repair (G5)", and links to the new code version and its Run panel.

**Build order:** 8.1 → 8.2 → 8.3 → 8.4 → 8.5 → 8.6.

## Epic 9: See history and cost

The tester compares two versions of a test plan or of test code as text, restores an earlier version as a new version, and sees the average model response time per session or page, counting fresh calls only.
**Covers:** P2-Versioning (rubric "Versioning and visibility", 2 pts); demo steps "a difference between artifact versions, and restoration of an earlier version". **Uses:** AD-4, AD-5 (versions, restore), AD-9, AD-18 (averages).
**Depends on:** Epics 5 and 6. It does not need Epic 7 or 8.

Self-check against the brief: "Store versions of test cases and code" → already done by 5.1 and 6.1; "show text differences" → 9.1; "restore an earlier version" → 9.2; "Display per-call token usage and response time" → done by 3.5; "plus a session or page-level average response time" → 9.3.

### Story 9.1: Compare two versions as text

As a tester,
I want to see what changed between two versions of a plan or of its code,
So that I can tell what I would be approving or restoring.

**Acceptance Criteria:**

**Given** a test plan or test code with two or more versions
**When** the tester calls `GET /api/v1/versions/{kind}/{id}/diff?from=a&to=b`
**Then** `v1/versions` returns a line diff computed by code: pretty-printed canonical JSON of `content` for a plan, and the rendered `.py` files for code (AD-5)
**And** identical versions say so, and an unknown kind, id or version answers 404

**Given** `GET /api/v1/versions/{kind}/{id}`
**When** the tester lists the versions
**Then** each shows its number, time, creator, what it was derived from, what it was restored from, and its approvals

### Story 9.2: Restore an earlier version

As a tester, I want to restore an earlier version, so that I can go back without losing history. `POST /api/v1/versions/{kind}/{id}/restore {version}` (`If-Match` on the latest number) appends a new version with `restored_from`. The restored version has no approvals and, for code, no validation results, so every gate applies again.

### Story 9.3: Average model response time

As a tester, I want the average model response time for my session and for each page, so that I know what the assistant costs in time. The averages come from the model call records, grouped by session and by `inspection_id`, count only fresh calls (`reused == false`), show the number of calls behind each, and never include browser time (AD-18).

### Story 9.4: History panel in the UI

As a tester, I want a History view for plans and code, so that I can browse versions, compare two of them with added and removed lines marked, and restore one. The usage panel shows the session and page averages.

**Build order:** 9.1 → 9.2 → 9.3 → 9.4.

## Epic 10: Package the final submission

A grader can set the system up and check it: setup instructions, architecture and limitations, model and resource configuration with rate limits, approved test cases and generated code, run evidence, model usage logs, and a demo script covering the whole required sequence.
**Covers:** rubric "Integration and code defense" (2 pts) and the brief's Phase 2 submission list. The optional creative bonus is written up here (candidate: the embedded live browser view).
**Depends on:** Epics 1–9.

### Story 10.1: Setup, architecture and limitations

As a grader,
I want to set the system up from the written steps and understand how it works,
So that I can run it and judge it.

**Acceptance Criteria:**

**Given** a clean clone on another machine
**When** the README is followed
**Then** the whole Phase 2 workflow runs, including the demo site

**Given** `docs/design-document.md` and `docs/resources.md`
**When** they are read
**Then** they describe the system as built: components, gates, validation, data layout, model configuration, hardware, measured times and tokens for the Phase 2 model calls, rate limits, reused versus fresh results, and known limitations
**And** they explain how to read a generated test and where each part of the assistant lives
**And** the design document says what changed in the architecture since Phase 1, including any change made after the Week 9 feedback, and why

### Story 10.2: Evidence package

As a grader, I want saved examples of real output, so that I can check the work without rerunning it. It holds approved test cases, the generated code, run results with screenshots, a repair with its evidence, and model usage logs, produced by the real system against the TA's example site (https://automationexercise.com/) and the demo site, with no secrets or cookies.

### Story 10.3: Demo script and rehearsal

As the team, we want a demo script for the brief's required sequence, so that nothing is missed in the discussion. It covers inspect, approve test cases, review code, approve execution, results, feedback, revise and rerun, rescan, locator repair and rerun, the ambiguous change, a version difference and a restore, plus the creative bonus: what it is, the problem it solves and how to see it work. Every step is rehearsed on a clean setup, and also tried on a site we didn't build, because the discussion uses a different site. A short recording of the end-to-end run is saved for the submission.

**Build order:** 10.1 → 10.2 → 10.3.

**Cleanup, left for this final phase so nothing changes under unfinished work** (see `deferred-work.md`): change the `gen:types` script so that running it on Windows no longer adds a `frontend: file:../..` dependency to `frontend/tools/typegen`, then check that type generation still works.
