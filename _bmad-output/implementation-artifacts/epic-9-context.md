# Epic 9 Context: See history and cost

<!-- Compiled from planning artifacts. Edit freely. Regenerate with compile-epic-context if planning docs change. -->

## Goal

The tester can compare two versions of a test plan or of test code as text, restore an earlier version as a new version without losing history, and see the average model response time for the session and for each page, counting fresh calls only. Storing versions of plans and code, and showing per-call tokens and time, were already built in earlier epics. This epic adds history, restore and averages on top. It covers the graded "versioning and visibility" capability and the demo steps that show a difference between artifact versions and the restore of an earlier version.

## Stories

- Story 9.1: Compare two versions as text
- Story 9.2: Restore an earlier version
- Story 9.3: Average model response time
- Story 9.4: History panel in the UI

## Requirements & Constraints

- Diffs are line diffs computed by code, with no model involved. Identical versions are reported as identical. An unknown kind, id or version returns 404.
- The version list shows, for each version, its number, time, creator, what it was derived from, what it was restored from, and its approvals.
- A restore never rewrites history. It appends a new version that records `restored_from`. The restored version has no approvals and, for code, no validation results, so every gate applies again.
- Averages come only from the model call records. They are grouped by session and by `inspection_id`, count only fresh calls (`reused == false`), count retries as separate calls, show how many calls are behind each average, and never include browser or test time.
- Constraints: no agent frameworks, no paid APIs, no secrets in the repo.

## Technical Decisions

**Boundaries**
- Backend feature `v1/versions` (`/api/v1/versions`, frontend `features/versions`). Averages belong with usage (`v1/usage`, usage panel). Features never import each other. They read artifacts, approvals and usage records only through `utils/store` and `utils/gates`.
- Endpoints: `GET /api/v1/versions/{kind}/{id}` (list), `GET /api/v1/versions/{kind}/{id}/diff?from=a&to=b`, `POST /api/v1/versions/{kind}/{id}/restore {version}` with `If-Match` on the latest version number. `kind` is `test_plan` or `test_code`.
- Frontend types are generated from OpenAPI and never edited by hand. Errors use `{error: {code, message, details}}`.

**Versions and storage**
- Every version file uses one envelope: `{kind, id, version, session_id, created_at, created_by, derived_from: [{kind,id,version}], restored_from, content_sha256, content}`.
- Only `store.append_version` assigns version numbers (n+1, under lock, exclusive create) and computes `content_sha256` as SHA-256 of canonical JSON of `content` (`sort_keys=True`, `separators=(",",":")`, UTF-8). Features never compute numbers or hashes.
- `v1/versions` is an allowed writer of `artifacts/test_plan/{tp}/v{n}.json` and `artifacts/test_code/{code}/v{n}.json`, for restore only. Validation records (`artifacts/test_code/{code}/validation.jsonl`) belong to codegen. Since a restored version has a new version number, it has no validation records of its own until it is validated again.
- Diff input: for a plan, pretty-printed canonical JSON of `content`. For code, the rendered `.py` files, which are rendered from `content` (`{page_objects, cases}`). The `.py` files are never the source of truth.
- Approvals `{gate, session_id, target: {kind,id,version}, content_sha256, approved_at}` live only in `approvals.jsonl` and are read through `gates`. They are bound to a version and its hash, so a restored version starts unapproved.

**Usage records**
- `usage/model_calls.jsonl` is written only by `model_client`, with one record per attempt, including cache hits marked `reused: true`. The relevant fields are `session_id`, `inspection_id`, `response_ms` (with `load_ms` and `wait_ms` kept separate), `reused` and `tokens_source`.
- Model times stay separate from the Runner's `browser_ms` and per-test `duration_ms`. They are never added together.

## UX & Interaction Patterns

- A History view for plans and code lists the versions. The tester picks two to compare, with added and removed lines marked, and can restore one.
- The usage panel shows the session average and the per-page averages, each with its call count. Model-backed output keeps the existing usage badge.
- Plain CSS, no component library. There is no separate UX design document.

## Cross-Story Dependencies

- Build order: 9.1, 9.2, 9.3, 9.4. Story 9.4 shows the work of 9.1 to 9.3 in the UI.
- Relies on plan versions (Epic 5), code versions and rendering, validation and gates (Epic 6), and the usage records and badge (Epic 3). It does not need Epic 7 or 8, but its history and restore must also handle code versions written by maintenance repairs, since maintenance is also a writer of test code versions.
- Known tooling issue (fix deferred to Epic 10): on Windows, `gen:types` can add a stray `frontend: file:../..` dependency under `frontend/tools/typegen`. Check those package files before any commit.
