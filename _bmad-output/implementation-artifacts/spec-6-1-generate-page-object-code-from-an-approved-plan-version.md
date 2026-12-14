---
title: 'Story 6.1: Generate Page Object code from an approved plan version'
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

**Problem:** A G1-approved test plan can't become code yet: there is no `v1/codegen`, no stored test code shape, and no renderer, so the brief's "Generate executable Playwright tests using POM" has nothing behind it.

**Approach:** Add the AD-12 test code contract, a deterministic builder (approved plan + stored Inspection → `TestCodeContent`) and a pure renderer (`TestCodeContent` → `pages/<page>.py` + `tests/test_<page>.py`), and expose `POST/GET /api/v1/codegen/code` gated by `codegen.generate`. No model call (decided with the tester); checks that can't be rendered are refused, never dropped.

## Boundaries & Constraints

**Always:**
- `gates.require("codegen.generate", session_id, tp_id, version)` before anything else touches the plan content.
- One code artifact per plan: generating for a plan that already has code appends to the same `code_id` (`expected_version` = its latest); the same built content as the latest version returns it with `changed: false`, writing nothing.
- Member locator = the Finding's best-ranked stored candidate with `match_count == 1`; if none is unique, its rank-1 candidate plus a `no_unique_locator` warning (returned, recomputed on every read, not stored).
- Page and plan text reach code only through `contracts.py_literal` (docstrings and `expect` messages included — never in `#` comments). Identifiers are built by code: ASCII-folded, `[a-z0-9_]`, no leading digit, not `keyword.iskeyword`/`softkwlist`, not `page`/`open`/`url`, ≤ 40 chars, de-duplicated with `_2`, `_3`, falling back to `<kind>_<n>` when empty.
- `render_code` output is byte-identical for identical content, imports only `re`, `pytest`, `playwright.sync_api` (`Page`, `expect`) and `pages.<page_module>`, uses pytest-playwright's `page` fixture, emits no fixtures/conftest.
- The renderability rule and `render_code` live in `backend/app/utils/` (shared later by `v1/test_design` 6.2, validation and versioning).

**Never:** call `model_client`/`agent_loop`; drop or weaken a check; write anything when refusing; build validation, live verification, locator swaps, G2 or UI (6.3–6.6); touch `frontend/`; change `gates.py` or Epic 5 behaviour.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| First generation | G1 on `tp` vN, all checks renderable | 201, v1 of new `code_id`, `derived_from` [test_plan vN, inspection v1], `created_by "codegen"`, files returned | N/A |
| No G1 | vN not approved | refused, nothing stored | 403 `gate_not_satisfied` (existing handler) |
| Unrenderable | untargeted `visible`/`hidden` without `value` (expected or precondition) | refused, nothing stored | 409 `not_renderable`, `details.items` = every `{tc_id, path}` (`expected[i]`/`preconditions[i]`) |
| Finding without candidates | a targeted Finding has `locators == []` | refused, nothing stored | 422 `no_locator`, `details.finding_ids` |
| Same again | same plan version, same built content | 200, latest version, `changed: false` | N/A |
| Newer plan version | G1 on vN+1, code exists | 201, next version of the same `code_id` | N/A |
| Unknown plan/version/code | bad `tp_id`, version, `code_id` | — | 404 `test_plan_not_found` / `version_not_found` / `test_code_not_found` |

</frozen-after-approval>

## Code Map

- `contracts/src/contracts/models.py`, `__init__.py` -- add + export `CodeStep {action: StepAction, member: str|None, value: str|None}`, `CodeCheck {member: str|None, description, check: CheckKind, attribute, value}`, `CodeCase {tc_id, test_name, title, purpose, notes: list[str], preconditions: list[CodeCheck], steps: list[CodeStep], expected: list[CodeCheck]}`, `Member {name, finding: FindingRef, strategy: LocatorStrategy, args}` (with `check_args`), `PageObject {class_name, module, url, members}`, `TestCodeContent {tp_id, plan_version, inspection_id, page_objects, cases}` (`__test__ = False` like `TestPlanContent`). Free-text preconditions → `notes`.
- `contracts/src/contracts/locators.py` -- reuse `py_literal`, `render_locator(candidate, page_var="self.page")`; unchanged.
- `backend/app/utils/code_render.py` (new) -- `unrenderable(content: TestPlanContent) -> list[{tc_id, path}]`, `identifier(...)` helpers, `render_code(content) -> dict[str, str]` (path → text).
- `backend/app/v1/codegen/{__init__,build,routes,schemas}.py` (new) -- builder, routes (prefix `/api/v1/codegen`, mirror `test_design/routes.py`'s `_version()` and `ApiError` style), request/response models (`GenerateCodeRequest {tp_id, version}`, `TestCodeVersion` = envelope fields + `content: TestCodeContent`, `files: list[{path, text}]`, `warnings`, `changed`).
- `backend/app/main.py` -- `include_router(codegen_router)`.
- `backend/app/utils/store.py` -- reuse `append_version`/`read_version`/`list_versions`/`list_dir`; `test_code` already in `VERSION_KINDS`. No change.
- `backend/app/utils/context.py` -- `inspection_path()` to read the plan's Inspection.
- `backend/tests/samples.py` -- its Findings f_002/f_003 have no locators; build a codegen-specific Inspection fixture in the new test file.
- `docs/design-document.md:109` -- §6.2: model no longer fills steps/assertions.

## Tasks & Acceptance

**Execution:**
- [x] `contracts/src/contracts/models.py`, `contracts/src/contracts/__init__.py`, `contracts/tests/test_contracts.py` -- code shapes + JSON round-trip test.
- [x] `backend/app/utils/code_render.py` -- renderability rule, identifiers, renderer (see Design Notes).
- [x] `backend/app/v1/codegen/build.py` -- plan + Inspection → `TestCodeContent` (one `PageObject` per Inspection: class from the `final_url` path's last segment, `/` → `HomePage`; module `<snake>_page`; url = `final_url or requested_url`; one member per distinct targeted Finding, in first-use order; member name from accessible_name → label → attributes name/id/placeholder, suffixed by kind `_button`/`_link`/`_input`/`_select`/`_checkbox`/…) + warnings.
- [x] `backend/app/v1/codegen/schemas.py`, `routes.py`, `backend/app/main.py` -- `POST /code` (201 new / 200 unchanged), `GET /code/{code_id}[?version=n]`, `GET /code?tp_id=` (list of 0 or 1 `TestCodeVersion` summaries: scan `artifacts/test_code/*` latest `content.tp_id`); module-level `threading.Lock` around find-or-create so two requests can't create two `code_id`s.
- [x] `backend/tests/test_code_render.py`, `backend/tests/test_codegen.py` -- I/O matrix, golden render (one plan using all 8 actions and all 10 checks + untargeted forms; compare to a literal expected string), determinism, `ast.parse` of every file, hostile names (`"""`, `"); import os #`, newline, non-ASCII, keyword `class`, duplicate names) produce valid identifiers and no injected statement.
- [x] `docs/design-document.md` -- rewrite §6.2: code is rendered from templates from the approved plan's structured steps/checks; no model call at generation.

**Acceptance Criteria:**
- Given a generated version, when `GET /api/v1/codegen/code/{code_id}` is called after a backend restart, then content, files and hash are identical to the POST response.
- Given the backend test suite, when run, then no `usage/model_calls.jsonl` line has feature `codegen`.

## Design Notes

Rendering (`p` = page-object variable, `m` = member; message = `py_literal(description)` when present):
- Test: `def test_<tc_id>_<slug(title)>(page: Page) -> None:` + docstring literal (title, purpose, `Precondition (not automated): …` notes); `p = LoginPage(page)`; `p.open()` unless step 1 is `goto`; checked preconditions → `expect(p.m, "precondition: …")…` once the start page is loaded: after `p.open()`, or right after step 1 when step 1 is `goto` (changed after implementation, approved by the tester — see Spec Change Log).
- Steps: `goto` → `page.goto(v)`; `select` → `p.m.select_option(v)`; others `p.m.<action>(v?)`.
- Checks: `visible/hidden/enabled/disabled/checked` → `to_be_<x>()`; `unchecked` → `not_to_be_checked()`; `text_contains` → `to_contain_text(v)`; `value_equals` → `to_have_value(v)`; `attribute_equals` → `to_have_attribute(a, v)`; `url_contains` → `expect(page).to_have_url(re.compile(re.escape(v)))`; untargeted `text_contains` → `expect(page.locator("body"))…`; untargeted `visible` with v → `expect(page.get_by_text(v).filter(visible=True).first).to_be_visible()`; untargeted `hidden` with v → `expect(page.get_by_text(v).filter(visible=True)).to_have_count(0)` (avoids strict-mode errors on repeated text; Playwright 1.65 supports `filter(visible=)`).
- Page module: `class LoginPage:` with `URL = <literal>`, `__init__(self, page: Page)`, `open()`, one `@property` per member returning `render_locator(member, page_var="self.page")`. Tests import `from pages.login_page import LoginPage`; Epic 7 runs `python -m pytest` from the job root, so `pages/` works as a namespace package.

## Verification

**Commands:**
- `cd backend && uv run pytest -q` -- expected: all pass (existing + new).
- `cd backend && uv run ruff check . ../contracts` -- expected: clean. `ruff format --check` only on files this story adds/changes (`app/v1/test_design/plan.py` is already unformatted at baseline; leave it).
- curl: approve a plan via `/api/v1/test_design/plans/{tp}/approve`, then `curl -X POST /api/v1/codegen/code -d '{"tp_id":…,"version":…}'` -- expected: 201 with two files.

## Implementation Notes

- Implemented by a dispatched subagent from this spec only; independently verified against the diff from `baseline_commit` (files: `contracts/src/contracts/{models,__init__}.py`, `contracts/tests/test_contracts.py`, `backend/app/utils/code_render.py`, `backend/app/v1/codegen/{__init__,build,routes,schemas}.py`, `backend/app/main.py`, `backend/tests/{codegen_samples,test_code_render,test_codegen}.py`, `docs/design-document.md`).
- Choices the spec left open: the test file is named after the page module (`tests/test_<page>_page.py`); `GET /code?tp_id=` returns full `TestCodeVersion` objects (0 or 1); `TestCodeContent.page_objects` is limited to exactly one (a plan has one Inspection); `import re` is emitted only when a `url_contains` check needs it.
- Verification: full backend + contracts suite in a `python:3.12-slim` container — 238 passed, 2 skipped (the pre-existing `RUN_OLLAMA_TESTS` live-model tests); `ruff check` clean; `ruff format --check` clean on every touched file. Every I/O matrix row has a passing test in `backend/tests/test_codegen.py`.
- Native Windows runs: `store._fsync_dir` raises `PermissionError` on unchanged baseline code (pre-existing, not from this story), so the suite was run in Linux.
- curl against a throwaway backend on a copy of `data/` with the real Epic 5 plan `tp_01M9REFJ…`: v4 (no G1) → 403 `gate_not_satisfied`; v5 (G1) → 201, `code_…` v1, `derived_from` [test_plan v5, inspection v1], no warnings, files `pages/practice_test_login_page.py` + `tests/test_practice_test_login_page.py`; repeat → 200 `changed: false`; `GET /code?tp_id=` → 1 entry.
- Precondition placement fixed after verification (tester-approved): when step 1 is `goto`, checked preconditions now render right after that goto instead of on `about:blank`; `codegen_samples.py` tc_2 precondition changed from `about:blank` to `/login` and the golden output updated. Re-run: 238 passed, 2 skipped; ruff clean.
- Locator swaps are not carried across plan versions yet (Story 6.5); the "unchanged" comparison will need to account for swaps then.

## Spec Change Log

- Verification found that rendering checked preconditions "before step 1" put them on `about:blank` whenever step 1 is `goto`, so they could never pass. Amended (tester-approved, 2026-12-13): preconditions are checked once the start page is loaded — after `p.open()`, or right after a leading `goto`. Avoids generated tests that fail before doing anything. KEEP: every other render rule and the golden test structure.
