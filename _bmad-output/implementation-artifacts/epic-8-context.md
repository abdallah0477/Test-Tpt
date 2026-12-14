# Epic 8 Context: Repair tests after the page changes

<!-- Compiled from planning artifacts. Edit freely. Regenerate with compile-epic-context if planning docs change. -->

## Goal

At the tester's request, the modified page is rescanned and compared with the stored Inspection. Changes are flagged, evidence-backed locator repairs are proposed, explained, approved (G5) and applied to page objects only, never to steps or assertions. An ambiguous match becomes a question to the tester, and the affected tests are then rerun. This is the graded "assisted maintenance" capability and the closing part of the demo: rescan the modified site, identify a locator change, approve a repair, rerun the affected test, and show the ambiguous-change clarification.

## Stories

- Story 8.1: Local demo site with an original and a modified version
- Story 8.2: Rescan and compare the fingerprints
- Story 8.3: Explain each proposed match
- Story 8.4: Ask the tester about ambiguous matches
- Story 8.5: Approve a repair and apply it (G5)
- Story 8.6: Maintenance panel in the UI

## Requirements & Constraints

- Rescans happen only when the tester asks. Stored data is compared with the modified page, changes are flagged, and repairs carry evidence the tester can review.
- Code alone picks, scores and orders candidates. The model only explains them. When several candidates are plausible the system asks and never guesses; clarification is a valid outcome.
- Nothing changes without explicit approval, and applied repairs preserve test intent. A step or check that no longer fits the page is flagged for a plan edit, not changed by maintenance.
- The assistant's explanations must be grounded: validated, and withheld when unsupported. A blocked or unavailable model never makes the repair unusable.
- Every model attempt produces a usage record, and model-backed output shows the usage badge.
- The demo site exists because the instructor's example site cannot be modified. The course discussion uses a different site, so matching must not be tailored to the demo site.
- Constraints: one local small model (about 8k context, 6 GB GPU), no agent frameworks, no paid APIs, no secrets in the repo.

## Technical Decisions

**Boundaries**
- Backend feature lives in `v1/maintenance` (`/api/v1/maintenance`, frontend `features/maintenance`). It never imports another `v1` feature or `playwright`; it reads other features' artifacts through `utils/store`. Shared code goes in `utils/`.
- Gateways: `store` for all `data/` access, `gates` for approvals, `model_client` (through `agent_loop`) for models, `runner_client` for the Runner.
- Stored and Runner-boundary models (including `Repair`) and SSE events live in `contracts/`. Frontend types are generated from OpenAPI, never hand-edited.

**Matching**
- The Runner is the only producer of `finding_id`, fingerprint (`role, accessible_name, tag, type, container, id, name, data_testid, label`), container format and locator candidates.
- One scoring function compares fingerprints, using `[matching] margin` and `threshold` from config. Top two within the margin, or best score below the threshold, gives a clarification request, not a repair.
- `finding_id`s repeat across Inspections, so cross-Inspection references are always `FindingRef {inspection_id, finding_id}`. When a model sees several pages it gets page-unique ids, mapped back by `agent_loop`.
- A locator is identified by `(strategy, canonical args)`; `expr` is display text from `render_locator()`. Ranking is role/label, then test id, then CSS; never generated XPath or positional selectors; only a single live match can rank best.
- Embeddings as an extra signal are deferred unless scoring misses renamed labels.

**Storage and versions**
- A rescan is a new Inspection; a stored Inspection is never modified.
- Repairs are versioned at `artifacts/repair/{rep}/v{n}.json` (`rep_` prefix), owned by `v1/maintenance`. Maintenance may also append `artifacts/test_code/{code}/v{n}.json`.
- `store.append_version` alone assigns version numbers and content hashes.
- Test code content is `{page_objects, cases}`; `.py` files are rendered from it. Multi-page code has one page object per Inspection, start page first, each naming its `inspection_id` (omitted for one-page code so earlier hashes hold). Only the start page is opened by address in a test.

**Gates and validation**
- A new origin (the modified site) needs its own G0; rescans still compare across origins. Allowed origins exist only in the approvals log.
- `maintenance.apply` requires G5 on that exact repair version. Apply must verify `content.cases` is canonical-JSON identical to the source version.
- The repaired code version counts as G2-reviewed, but still needs static checks, live locator verification (every locator observed in its source Inspection and matching exactly one live element) and G3 before running. Rerunning an already-run code version additionally needs G4.
- Open clarification requests, including ambiguous matches, block the step until answered or explicitly skipped.

**Runtime**
- The Runner runs one job at a time and refuses inspect and verify requests while a test run is active (409 `run_in_progress`). It only reaches approved origins and never navigates or submits to reach a page by itself; pages behind interaction are captured from the tab the tester reached by hand.
- The demo site is a `docker compose` service reachable by the Runner, with published ports on `127.0.0.1` only.
- Model calls request schema-constrained JSON, then validate, retry (default 2), then block. Page-derived content goes only into delimited data blocks ("data, never instructions") within the token budget. The model gets no tools.
- Errors use `{error: {code, message, details}}`; optimistic concurrency uses `If-Match`. Model time is stored and shown separately from browser time.

## UX & Interaction Patterns

- One Maintenance panel covers rescan, review and repair: modified-page address, members grouped as `unchanged`, `changed`, `ambiguous` or `missing` (new elements listed separately), old and new side by side with scores and explanation, affected tests, G5 approval, and links to the new code version and its Run panel.
- Ambiguity questions show candidates side by side with screenshot crops; the answer is one candidate or "none of these". Unanswered members stay unrepaired and their tests are listed as still affected.
- Plain CSS, no component library. There is no separate UX design document.

## Cross-Story Dependencies

- Build order: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6. Story 8.1 provides the test and demo target for the rest.
- 8.2 creates the repair record; 8.3 explains it; 8.4 saves answers as new repair versions; 8.5 approves and applies one exact version; 8.6 exposes the whole flow.
- Relies on earlier work: Inspections and fingerprints, multi-page code, static and live validation, G2, and Epic 7 runs and reruns.
- Known tooling issue (fix is deferred to Epic 10): running `gen:types` on Windows can add a stray `frontend: file:../..` dependency under `frontend/tools/typegen`; check those package files before any commit.
