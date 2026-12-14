---
title: 'Average model response time'
type: 'feature'
created: '2026-12-14'
status: 'done'
baseline_commit: 'NO_VCS'
route: 'dispatch'
review_loop_iteration: 0
context: ['{project-root}/_bmad-output/implementation-artifacts/epic-9-context.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The tester sees time per call but not what the assistant costs on average for the session or for one page.

**Approach:** The session usage response gains averages computed from the model call records: one for the session and one per page (`inspection_id`), fresh calls only, each with its call count.

## Boundaries & Constraints

**Always:**
- Source: `usage/model_calls.jsonl` records of the session, read through `store`. Only `reused == false` records count; every attempt (retries included) is one call. Records with no time are skipped and counted as `calls_without_time`.
- `GET /api/v1/usage/{session_id}` (existing) adds `averages: {session: Avg, pages: [Avg]}` where `Avg = {inspection_id|null, url|null, calls, mean_ms, …}`. Page entries are ordered by first call; calls with no `inspection_id` form one entry with `inspection_id: null`. `url` comes from the stored Inspection.
- Never mixes in browser time, test duration or wait time; reused calls are excluded and their number is shown separately.

**Never:** Store averages (always computed on read); change model call records.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Mixed calls | 3 fresh (1000, 2000, 3000 ms) + 1 reused | session mean 2000 ms over 3 calls, 1 reused shown | N/A |
| Two pages | calls on two Inspections | one entry each with its own mean and count | N/A |
| No calls | new session | `calls: 0`, mean `null` | N/A |

**Decided by the tester:** the average is model response time only (`response_ms`, the same number as the usage badge); load time is reported beside it as its own average (`mean_load_ms`, over calls that had a load), never added in.

</frozen-after-approval>

## Code Map

- `backend/app/v1/usage/routes.py` -- `SessionUsage`, `ResponseUsage`; badge totals already count fresh calls only. Add the averages here (or a small `averages.py` beside it).
- `contracts/src/contracts/models.py:ModelCallRecord` -- `session_id`, `inspection_id`, `response_ms`, `load_ms`, `wait_ms`, `reused`.
- `backend/app/utils/context.py` -- reading a stored Inspection for its `final_url`/`requested_url`.
- `backend/tests/` -- existing usage tests (grep `api/v1/usage`) and fixtures to extend.

## Tasks & Acceptance

**Execution:**
- [ ] `backend/app/v1/usage/` -- averages on the session usage response.
- [ ] `backend/tests/` -- matrix rows.

**Acceptance Criteria:**
- Given any records, then the session's `calls` equals the sum of its pages' `calls`.

## Implementation Notes

- Verified 2026-12-14 on macOS: backend 525 passed, 2 skipped; ruff clean; matrix rows in `tests/test_assistant.py` (`test_averages_*`). `calls` counts fresh calls with a time; `calls_without_time`, `reused_calls`, `load_calls` are reported beside it.

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- `cd backend && uv run pytest -q && uv run ruff check . ../contracts` -- expected: all pass.
