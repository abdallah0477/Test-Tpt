---
title: "Story 6.2: Clarify checks that can't be turned into code"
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

**Problem:** Code generation (6.1) refuses an approved plan with 409 `not_renderable` when an untargeted `visible`/`hidden` check has no `value` (e.g. "error message is visible"), but nothing asks the tester for the missing text, so the only way out is a manual edit. The brief requires asking for clarification when evidence is insufficient.

**Approach:** Extend 5.3's plan clarification: once no open assumption is left, `/clarify` picks the first unrenderable check (same rule as 6.1, `utils/code_render.unrenderable`), stores a turn with `reason: not_renderable` and a question built by code (no model call); answering sets that check's `value` to the tester's exact text through 5.2's edit path, creating a new plan version that needs G1 again.

## Boundaries & Constraints

**Always:**
- Pick order: open assumptions first (5.3, unchanged, model-phrased); only when none is open, the first `unrenderable(content)` item whose latest turn is not a skip. Neither left → 409 `no_open_assumptions` (existing code; message "nothing left to clarify").
- `/clarify` keeps its contract (202 `PlanJob`, SSE on `/events/{job_id}`). For a `not_renderable` pick the job makes no model call and writes no AssistantResponse or usage record: it stores the turn via `plan.add_turn` (`reason="not_renderable"`, `target=None`) and finishes with `DoneData(result_kind="clarification_turn", result_id=<clr_id>)`.
- Question text is code-built and quotes plan text only as data: `{tc_id} "{title}" expects "{description}" to be {visible|hidden} on the page, but no text was given to look for. What exact text {does the page show|should not be shown}?`
- Answer on a `not_renderable` turn: `value` = trimmed answer, `description`/`check` unchanged, basis `tester_confirmed`, through `apply_edit` (5.2 + 5.6 rules), `created_by="tester"`, then the turn closes. Empty → 422 `invalid_answer` (existing).
- `PlanClarificationTurn.reason: Literal["assumption", "not_renderable"] = "assumption"`, so stored turns still load; 5.3 turns get `reason="assumption"`.

**Never:** change 5.3's assumption pick, prompt, `/clarification` (store-from-response) or answer behaviour for assumption turns; change `v1/codegen` (it keeps answering 409 `not_renderable`, including after a skip); touch `frontend/` or regenerate `schema.d.ts` (6.6 does).

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Assumption open | plan has an open assumption and an unrenderable check | `/clarify` behaves exactly as 5.3 (model question) | as 5.3 |
| Unrenderable pick | no open assumption; `expected[1]` of tc_2 is untargeted `visible`, no value | 202; job done `result_kind "clarification_turn"`; turn stored with `reason not_renderable`, code question; no model call, no usage line | N/A |
| Answer | tester answers `"  Invalid password "` | new plan version: that item's `value == "Invalid password"`, basis `tester_confirmed`; turn closed; `unrenderable` no longer lists it | 422 `invalid_plan` if 5.2/5.6 rules fail |
| Skip | tester skips the turn | turn closed as skipped; next `/clarify` picks the next unrenderable item, or 409 when none | codegen still 409 `not_renderable` |
| Nothing left | no assumption, no unrenderable (or all skipped) | — | 409 `no_open_assumptions` |
| Old turns | `clarification.json` written before this story | loads; `reason == "assumption"` | N/A |

</frozen-after-approval>

## Code Map

- `contracts/src/contracts/models.py` -- `PlanClarificationTurn`: add `reason` (above); round-trip test in `contracts/tests/test_contracts.py`.
- `backend/app/utils/code_render.py` -- reuse `unrenderable(content) -> [{tc_id, path}]`; no change.
- `backend/app/v1/test_design/plan.py` -- `OpenAssumption` (tc_id, path, item) is reused for picks; add `next_unrenderable(content, turns)` (reuse `_skipped_keys`, `resolve_item`); `add_turn(tp_id, question, item, reason="assumption")`; `build_answer_edit(..., reason)` sets `value` (not `description`) when `reason == "not_renderable"`; a small `unrenderable_question(case_title, item)` builder.
- `backend/app/v1/test_design/routes.py` -- `clarify()`: pick assumption first (unchanged branch), else unrenderable → job runner that adds the turn and returns the `DoneData` above (start it with `jobs.start(agent_loop.allocate_response_id(), session_id, runner)` exactly like the existing branch; that id is only the job id here — no response file is written under it); `answer_plan_clarification()`: pass `turn.reason` to `build_answer_edit`.
- `backend/tests/test_test_design.py` -- reuse `one_plan`, `edit`, `echeck`, `fake` helpers and the existing 5.3 clarify tests' pattern for following a job to `job_done`.

## Tasks & Acceptance

**Execution:**
- [x] `contracts/src/contracts/models.py`, `contracts/tests/test_contracts.py` -- `reason` field + default-loading test.
- [x] `backend/app/v1/test_design/plan.py` -- pick, question, add_turn/answer reason handling.
- [x] `backend/app/v1/test_design/routes.py` -- `/clarify` branch and answer wiring; update the module docstring flow.
- [x] `backend/tests/test_test_design.py` -- every I/O matrix row; assert the fake model was not called and no `usage/model_calls.jsonl` line was added on the unrenderable path; after answering and approving the new version, `POST /api/v1/codegen/code` returns 201.

**Acceptance Criteria:**
- Given all existing 5.3 clarification tests, when the suite runs, then they pass unchanged.

## Verification

**Commands:**
- backend, in Linux (`store._fsync_dir` fails natively on Windows at baseline): `uv run pytest -q` -- all pass; `uv run ruff check . ../contracts` -- clean; `ruff format --check` on touched files except `app/v1/test_design/plan.py`, which has one pre-existing unformatted signature (`recomputed_basis`) — keep new code formatted, don't reformat that line.

## Implementation Notes

- Implemented by a dispatched subagent from this spec only. Verified against a working-tree snapshot taken before dispatch (`git stash create` → `eb78534e3c730168a15254b08dec0dd2df9aa316`, because 6.1/5.6 work is uncommitted on top of `baseline_commit`). 6.2 touched only `contracts/src/contracts/models.py`, `contracts/tests/test_contracts.py`, `backend/app/v1/test_design/{plan,routes}.py`, `backend/tests/test_test_design.py`; 6.1, 5.6 and frontend files untouched.
- Subagent choices kept: `unrenderable_question(tc_id, case_title, item)` takes `tc_id` explicitly; with no `description` the question quotes the check kind.
- Fixed in verification: `/clarify` stores the not-renderable turn itself, so calling it twice before answering stored a duplicate open turn for the same item. The job now reuses the item's open turn; test `test_repeated_clarify_reuses_the_open_unrenderable_turn`.
- Verification: backend + contracts in a `python:3.12-slim` container — 265 passed, 2 skipped (pre-existing `RUN_OLLAMA_TESTS`); `ruff check` clean; only `ruff format` difference is the pre-existing `recomputed_basis` signature in `plan.py`. Every I/O matrix row has a passing test; all 5.3 tests pass unchanged.
- curl on a copy of `data/` with the real plan `tp_01M9REFJ…`: `/clarify` on v5 → 409 "nothing left to clarify"; edited copy (tc_1 expects "error message" visible, no text) approved as v6 → codegen 409 `not_renderable` [tc_1 expected[0]]; `/clarify` → job_done `clarification_turn`, code-built question; answer " Your password is invalid! " → v7 value trimmed, basis `tester_confirmed`; codegen v7 → 403 before G1, 201 after, rendering `expect(page.get_by_text("Your password is invalid!").filter(visible=True).first, "error message").to_be_visible()`.
- Left for 6.6: the UI's onDone for `/clarify` still expects a model response id; it must handle `result_kind "clarification_turn"` (refresh turns) and enable clarifying when only not-renderable checks remain. `schema.d.ts` not regenerated (also 6.6).
