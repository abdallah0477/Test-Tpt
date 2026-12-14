---
title: 'Story 6.3: Static validation of generated code'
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

**Problem:** Generated code (6.1) is stored without any check, so nothing proves it parses, lints, stays inside the allowed imports, or uses only observed unique locators — the brief requires "Validate syntax and verify locators against observed page elements before execution", and G2 (6.5) needs a passed record.

**Approach:** A static validator in `v1/codegen` renders a code version into a temp folder and runs four checks (syntax, ruff, AST allowlist, stored-locator check) without importing or executing it; the result is appended as a `ValidationRecord` (kind `static`) to `artifacts/test_code/{code_id}/validation.jsonl`, automatically after each new version and on demand.

## Boundaries & Constraints

**Always:**
- Checks, all run (no early stop), every finding becomes a problem `{file, line, rule, message, member}`:
  1. `ast.parse` per file → rule `syntax`.
  2. `ruff check --isolated --no-cache --output-format json <tmpdir>` (default rule set; binary from the `ruff` package's `find_ruff_bin()`, 30 s timeout) → rule = ruff code. Ruff missing, timing out or exiting abnormally → one problem `ruff_unavailable`; never a pass.
  3. AST allowlist → rule `allowlist`: imports only `re`, `pytest`, `playwright.sync_api`, and `pages.<the content's page module>`; no `Name` or call of `os`, `subprocess`, `socket`, `sys`, `open`, `eval`, `exec`, `compile`, `__import__`, `getattr`, `globals`, `locals`; no dunder `Attribute`/`Name` (defining `__init__` is fine).
  4. Each member's `(strategy, args)` exists among its Finding's candidates in the source Inspection with `match_count == 1` → rule `locator` (with `member`); missing Finding or candidate also fails.
- `passed` is true only with zero problems. Record: `ValidationRecord {code_id, version, content_sha256, kind: "static", passed, problems, checked_at}` in `contracts` (AD-3; 6.4 adds `live`).
- `validation.jsonl` is written only by `v1/codegen` via `store.append_jsonl`; add that row to the AD-4 ownership table in the architecture spine.
- `POST /code` validates each newly appended version before responding (not the `changed: false` path). `POST /code/{code_id}/validate {version}` re-runs and appends a new record. `GET /code/{code_id}/validation?version=n` returns `{static: latest record for n | null}` (shape ready for `live`).
- `ruff==0.17.6` moves from the dev group to runtime `dependencies`; `uv.lock` updated; `uv sync --frozen --no-dev` (the backend image) still works.

**Never:** import, `exec` or run the generated files or pytest on them; call the model or the Runner; change `render_code`, `build`, the stored content or 6.1's `warnings`; touch `frontend/`.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Clean generation | G1 plan → `POST /code` (201) | one record appended: `passed true`, `problems []` | N/A |
| Unchanged | same `POST /code` again (200 `changed:false`) | no new record | N/A |
| Re-validate | `POST /code/{id}/validate {version}` | 200, a second record for that version | 404 unknown code/version |
| Non-unique locator | member's stored candidate `match_count 2` | `passed false`, problem `locator` with `member` | N/A |
| Unobserved locator | member identity not among the Finding's candidates | `passed false`, problem `locator` | N/A |
| Ruff broken | binary missing / timeout | `passed false`, problem `ruff_unavailable` | N/A |
| Hostile page text | accessible name `"); import os #` | renders, record `passed true` | N/A |

</frozen-after-approval>

## Code Map

- `contracts/src/contracts/models.py`, `__init__.py`, `contracts/tests/test_contracts.py` -- `ValidationProblem`, `ValidationRecord` (kind `Literal["static"]`), round-trip test.
- `backend/app/v1/codegen/validate.py` (new) -- `check_syntax`, `check_ruff(dir)`, `check_allowlist(path, text, page_module)`, `check_locators(content, inspection)`, `validate(code_id, envelope, inspection) -> ValidationRecord` (appends). Reuse `utils/code_render.render_code`; mirror `build.warnings()`' identity matching (`LocatorCandidate.identity()`).
- `backend/app/v1/codegen/routes.py`, `schemas.py` -- validate after `append_version` in `generate_code`; `POST /code/{code_id}/validate` (body `{version}`), `GET /code/{code_id}/validation`; reuse `_version()`/`_inspection()` and 404 codes.
- `backend/app/utils/store.py` -- reuse `append_jsonl`/`read_jsonl`; `_version_numbers` ignores non-`v{n}.json` files, so the jsonl can live in the artifact folder. No change.
- `backend/pyproject.toml`, `backend/uv.lock` -- ruff to runtime deps.
- `_bmad-output/planning-artifacts/architecture/architecture-Test-Tpt-2026-11-20/ARCHITECTURE-SPINE.md` -- AD-4 table: add `artifacts/test_code/{code}/validation.jsonl | v1/codegen | append_jsonl` after the `test_code` row.
- `backend/tests/codegen_samples.py`, `test_codegen.py` -- reuse fixtures; tamper by `store.append_version` of a hand-edited `TestCodeContent` (members only; the renderer controls imports, so test `check_allowlist` directly on hand-written source).

## Tasks & Acceptance

**Execution:**
- [x] contracts -- record shapes + test.
- [x] `backend/app/v1/codegen/validate.py` -- the four checks and the record.
- [x] `routes.py`, `schemas.py` -- auto-validate, validate and read endpoints.
- [x] `pyproject.toml`, `uv.lock` -- ruff runtime dep.
- [x] `ARCHITECTURE-SPINE.md` -- ownership row.
- [x] `backend/tests/test_codegen_validate.py` (new) -- every I/O matrix row; `check_allowlist` rejects each forbidden import/name/dunder and accepts the golden render; a ruff finding (hand-written file with an unused import) maps to `{file, line, rule "F401"}`; validation never imports the files (assert `sys.modules` has no `pages.*`).

**Acceptance Criteria:**
- Given the backend image build (`uv sync --frozen --no-dev`), when validation runs in it, then ruff is found and a clean generation passes.

## Verification

**Commands:**
- backend, in Linux (`store._fsync_dir` fails natively on Windows at baseline): `uv run pytest -q` -- all pass; `uv run ruff check . ../contracts` -- clean; `ruff format --check` on touched files.
- `uv sync --frozen --no-dev` in a clean `python:3.12-slim` container, then `uv run --no-dev python -c "from ruff import find_ruff_bin; print(find_ruff_bin())"` -- prints a path.

## Implementation Notes

- Implemented by a dispatched subagent from this spec only. Verified against a tracked-file snapshot (`git stash create` → `399ccb2d838a87de5b7c2fab0ec6252a88009590`) plus saved copies of the untracked 6.1/5.6 files (the codegen folder is still uncommitted). 6.3 changed: `contracts/src/contracts/{models,__init__}.py`, `contracts/tests/test_contracts.py`, `backend/app/v1/codegen/{routes,schemas}.py` (+48/−6), new `backend/app/v1/codegen/validate.py`, new `backend/tests/test_codegen_validate.py`, `backend/pyproject.toml`, `backend/uv.lock` (10 lines: ruff dev → runtime; `revision` header written by the pinned uv 0.13.9), `ARCHITECTURE-SPINE.md` (AD-4 row + data-tree line). Nothing else changed.
- Subagent choices kept: `ValidationRecord` enforces `passed == (no problems)`; `GET /code/{id}/validation` defaults to the latest version and returns `{version, static}`; ruff runs with the temp folder as its working directory so isort treats `pages` as first-party; a failed validation does not block `POST /code` (G2 in 6.5 requires a pass).
- Checked: ruff 0.17.6's `--isolated` default set is 407 rules but has no line-length rule, so long plan descriptions don't fail validation; the golden render and a real plan pass.
- Verification: backend + contracts in a `python:3.12-slim` container — 310 passed, 2 skipped (pre-existing `RUN_OLLAMA_TESTS`); `ruff check` clean; `ruff format --check` clean on touched files. Every I/O matrix row has a passing test.
- Acceptance (image-like `uv sync --frozen --no-dev`, copy of `data/`): pytest absent, `find_ruff_bin()` → `/work/backend/.venv/bin/ruff`; `POST /code` for real plan `tp_01M9REFJ…` v5 → static record `passed true, problems []`; `POST /validate {version: 1}` → 200 and a second record; unknown version → 404.
- The spine edit is a planning-artifact change, so 6.4's step 01 must recompile `epic-6-context.md`.
