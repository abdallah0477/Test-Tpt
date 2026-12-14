# Epic 6 Context: Generate and review Page Object Model tests

<!-- Compiled from planning artifacts. Edit freely. Regenerate with compile-epic-context if planning docs change. -->

## Goal

The tester turns one G1-approved test plan version into executable Playwright tests built on Page Object Model classes. Code is rendered from templates (no model call) and checked before anything runs: syntax, lint, an import allowlist, and locator checks against both the stored Inspection and the live page. When an approved check can't be turned into code, the tester is asked for the missing detail instead of the system guessing. The tester can swap a member to another observed locator, then approves one exact code version (G2). This covers the brief's "Test implementation" area: executable POM tests, syntax and locator validation before execution, and code review.

## Stories

- Story 6.1: Generate Page Object code from an approved plan version (done)
- Story 6.2: Clarify checks that can't be turned into code (done)
- Story 6.3: Static validation of generated code (done)
- Story 6.4: Live locator verification in the Runner (done)
- Story 6.5: Swap a locator and approve the code (G2) (next)
- Story 6.6: Code review panel in the UI

## Requirements & Constraints

- No model call in generation, not-renderable clarification, validation or review.
- Test intent is preserved: no check is dropped or weakened. Review edits change locators only; `cases` must stay canonical-JSON identical. Changes to steps or checks are a new plan version that needs G1 again.
- Page content is data. Actions must target exactly one element. No XPath or positional selectors.
- Any new code version is unapproved. G2 applies to one exact version and hash.
- G2 is refused for an old version, a hash mismatch, or unless that version's latest static **and** latest live records both passed. `execution.run` stays a stub until the execution epic.
- Browser time (`browser_ms`) is labelled as such and shown separately from model time.

## Technical Decisions

### Content and API (`/api/v1/codegen`)

- `TestCodeContent {tp_id, plan_version, inspection_id, page_objects (exactly one), cases}`; `PageObject {class_name, module, url, members}`; `Member {name, finding: FindingRef, strategy, args}` (names unique). `.py` files are rendered from content by `utils/code_render.render_code`, never the source of truth.
- `POST /code {tp_id, version}`: gated by `codegen.generate`; 201 new, 200 with `changed: false` when built content equals the latest. Refusals: 403 `gate_not_satisfied`, 409 `not_renderable` (`details.items: [{tc_id, path}]`), 422 `no_locator`.
- `GET /code/{code_id}[?version=n]` and `GET /code?tp_id=` (list of 0 or 1, latest) return `TestCodeVersion {code_id, version, versions, session_id, created_at, created_by, derived_from, restored_from, content_sha256, content, files: [{path, text}], warnings: [{code, member, finding_id, message}], changed}`. `no_unique_locator` warnings are recomputed on read. There is no locator `expr` or match count in this shape; they live on the Finding's candidates in the Inspection.
- `POST /code/{code_id}/validate {version}`: synchronous static run, returns the new record (no job, no SSE).
- `POST /code/{code_id}/verify {version}`: 202 `{job_id: vfy_...}`, or 403 without G0 (a failed `gate` record is still appended). `GET /events/{job_id}` streams SSE; `job_done` has `result_kind "validation"`, `result_id` = code_id, `result_version`. `job_done` does **not** mean it passed; re-read the records.
- `GET /code/{code_id}/validation[?version=n]` returns `{version, static, live}`: latest record of each, or null.
- One code artifact per plan. `v1/codegen` is its writer; store allocates versions and hashes, with `expected_version` for optimistic concurrency.

### Validation records

- `artifacts/test_code/{code_id}/validation.jsonl`, appended only by `v1/codegen`.
- `ValidationRecord {code_id, version, content_sha256, kind: "static"|"live", passed, problems, checked_at, counts: [{member, match_count}]|null, final_url|null, browser_ms|null}`; `passed == (no problems)`. The last three are null on static records.
- `ValidationProblem {file?, line?, rule, message, member?}`. Static rules: `syntax`, ruff codes, `ruff_unavailable`, `allowlist`, `locator`. Live rules: `locator_live`, `unreachable`, `timeout`, `runner_error`, `gate` (only `locator_live` carries file, line and member).
- `validate.latest_record(code_id, version, kind)`: the last appended line wins.
- `POST /code` statically validates each newly appended version before responding; failure does not block it. Static `locator` requires the member's `(strategy, args)` among its Finding's stored candidates with `match_count == 1`.
- Live passes only if the page loaded and every member counts exactly 1 (a redirected page where all still match passes; a version with no members passes once loaded). If the backend stops mid-job no record is written, so an earlier one stays latest. A live pass can go stale if the site changes; G2 reads only the latest record.

### For 6.5

- `PUT /code/{code_id}/members/{member} {strategy, args}` with `If-Match: <version>` accepts only a candidate of that member's Finding in the source Inspection. The new version is unvalidated and unapproved. The existing plan edit route shows the `If-Match` pattern (428 missing, 400 invalid).
- Swaps are not yet carried across plan versions: generation from a newer plan version must keep them for Findings still targeted, and the "unchanged" comparison must account for them.
- `POST /code/{code_id}/approve {version, content_sha256}` records `Gate.G2` through `gates.record` with a `test_code` `VersionRef`. Plan approval is the model (409 `version_conflict`, `content_mismatch`). Only `utils/gates.py` reads or writes approvals.

### Testing

- Run the backend suite in Linux/Docker (`python:3.12-slim`): native Windows hits a pre-existing `store._fsync_dir` `PermissionError`.

## UX & Interaction Patterns

- Code panel next to the Test plan panel. Generate is enabled only when the latest plan version has G1; `not_renderable` opens the plan's clarification panel.
- No approval read endpoint exists, and `TestCodeVersion` carries no approval state. The plan panel knows G1 only from the approve response held in local state (lost on reload); 6.6 has to account for this for both G1 and G2.
- 6.2 clarification: `/clarify` asks open assumptions first, then unrenderable checks. For the latter, `job_done` is `result_kind "clarification_turn"`, `result_id` = `clr_` id, and the turn (`reason: not_renderable`) is already stored: refresh turns. The current UI passes `result_id` to `addTurn` as a response id, and disables Clarify when no assumption is open; both must change. The answer is the exact text to look for and creates a new plan version needing G1. A skipped check keeps generation at 409 until the plan is edited.
- 6.4: show live counts from `live.counts` and `browser_ms`; surface failures without a member (unreachable, timeout, runner, gate) from `problems`, including the redirect message asking for manual sign-in in the visible browser.
- Also: read-only file tabs with line numbers; members table with Finding links, locator `expr`, stored and live counts, and a swap dropdown of the Finding's candidates; Validate and Verify actions (SSE progress for Verify); problems linked to file and line; version picker; Approve locked until both checks pass for the version shown.
- TypeScript types are generated, never hand-edited: `schema.d.ts` needs regenerating (`npm run gen:types`), as it has no codegen routes yet.

## Cross-Story Dependencies

- Depends on Epics 1 to 5: stored Inspection and candidates, Runner, G0, G1-approved plan, plan edit and clarification flows.
- 6.5 before 6.6 (the panel needs the swap and approve endpoints).
- Out of scope: running tests (G3/G4, execution epic), repairs (maintenance epic), diff and restore of code versions (versioning epic).
