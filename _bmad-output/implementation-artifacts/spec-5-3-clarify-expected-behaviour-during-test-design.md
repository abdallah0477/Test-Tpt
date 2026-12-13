---
title: 'Story 5.3: Clarify expected behaviour during test design'
type: 'feature'
created: '2026-12-09'
status: 'done'
route: 'dispatch'
review_loop_iteration: 0
context: []
baseline_commit: '220259b2a163907baf22a03301a0ba74812ee665'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** A test plan can be full of `assumption`-basis items (things the model guessed but the Inspection can't verify) with no way for the assistant to proactively ask about them — the tester has to notice and fix each one manually through Story 5.2's edit endpoint.

**Approach:** Add a one-question-at-a-time clarification flow scoped to a test plan: code picks the next open (unskipped) assumption deterministically, the model phrases a grounded question about it (reusing `utils/agent_loop`), the tester answers (which internally reuses Story 5.2's validated edit path to set `basis: tester_confirmed`) or skips (which just marks the turn, leaving the item an assumption).

## Boundaries & Constraints

**Always:**
- One assumption clarified per `/clarify` call; code chooses it (first case in order, preconditions before expected results) — never the client, never the model.
- Turns are stored in a new mutable file `artifacts/test_plan/{tp_id}/clarification.json` (`{rev, turns: [PlanClarificationTurn]}`), written with the existing `store.update_json` (rev-counter concurrency), not `append_version` — this isn't a content version, it's turn bookkeeping.
- A turn is keyed by `{tc_id, path}` (the same addressing 5.2 introduced for validation problems: `"preconditions[0]"`, `"expected[2]"`), not by plan version, so a turn survives later unrelated edits.
- "Open assumptions" = every precondition/expected result across all cases of the **latest** version with `basis: assumption`, excluding any whose most recent turn (by `{tc_id, path}`) is `skipped`. No open items → `/clarify` answers 409 `no_open_assumptions`.
- Answering a turn builds one edit case internally and calls the same validated apply path Story 5.2 uses (`plan.apply_edit`/the `PUT` logic) — it is not a separate, narrower rewrite of that logic. The targeted item's `description`/`value` become the tester's wording; `basis` becomes `tester_confirmed` unless `holds_now()` already proves it `observed` (same rule as 5.2 — code's proof always wins).
- If the targeted `{tc_id, path}` no longer resolves in the latest version when answered (case deleted, item removed) → refused with a clear error, nothing written, turn left unanswered.
- A question may reference any Finding of the Inspection, not only Scope (same widened rule as 5.2).
- `PlanClarificationTurn` is a genuinely stored, cross-boundary shape, so it lives in `contracts/` (unlike 5.2's backend-only edit-request schemas) — same tier as `TestPlanContent`/`TestCase`.

**Never:**
- No batching multiple questions into one model call.
- No client-chosen target for `/clarify` — selection is code's job.
- No duplicate validation: the answer path must call into 5.2's existing case-building/validation, not reimplement target/action/basis rules.
- No change to `store.append_version` or its `expected_version` option — this story's only `store.py` touch is documentation (the path-ownership table), not behavior.
- No work on Story 5.4 (G1 approval) or 5.5 (UI).

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Happy-path question | plan has an open assumption | `POST /clarify` → job → `job_done.response_id`; response cites the targeted item/Finding | N/A |
| Nothing to ask | no open (unskipped) assumptions | nothing started | 409 `no_open_assumptions` |
| Persist the question | a validated clarification response exists | `POST /clarification {response_id}` stores a new turn with its `{tc_id, path}` | N/A |
| Answer | stored unanswered turn, item still in latest version | new plan version written, item `basis: tester_confirmed`, turn's `answer`/`answered_at` set | N/A |
| Answer, item gone | targeted item no longer exists in latest version | nothing written, turn stays unanswered | clear 4xx, e.g. `item_not_found` |
| Skip | stored unanswered turn | turn marked `skipped`; item's `basis` untouched (`assumption`) | N/A |
| Re-clarify after skip | the skipped item is the only open one | `/clarify` still answers 409 `no_open_assumptions` (it's excluded) | N/A |
| List turns | any plan with turns | `GET /clarification` returns all turns, oldest first | N/A |

</frozen-after-approval>

## Code Map

- `backend/app/utils/agent_loop.py:298` `run(..., mode: Literal["summary", "clarification", "suggestions", "test_plan"] = "summary")` — add a new literal value (e.g. `"plan_clarification"`) to this tuple; `Claim` (line 98) is the base the question-output model should extend, matching `v1/assistant/schemas.py`'s `Question(Claim)` pattern.
- `backend/app/v1/assistant/routes.py:50-67` `_start_clarification` / `backend/app/v1/assistant/prompts.py:85` `clarification_parts` / `:112` `clarification_check` — the exact precedent to mirror: one grounded question, `LoopScope(inspection)` (whole Inspection, not Scope-restricted), a `check` hook enforcing exactly one question. Build the test_design-local equivalent in `plan.py`/`prompts.py`, not by importing across feature folders.
- `contracts/src/contracts/models.py:211` `ClarificationTurn` — the session-level precedent shape; add a new `PlanClarificationTurn {clr_id, tc_id, path, target: FindingRef | None, question, answer, skipped, asked_at, answered_at}` nearby. Register it in `contracts/src/contracts/__init__.py` (import block ~line 18-56, `__all__` ~line 59-90) the same way `ClarificationTurn` is.
- `backend/app/utils/store.py:1-19` — update the path-ownership table docstring to add `artifacts/test_plan/{tp_id}/clarification.json  v1/test_design  update_json`. No functional change to `store.py`.
- `backend/app/v1/test_design/plan.py` — `apply_edit`/`build_edit_case` (added in 5.2) are the functions the answer path must call into; `max_case_number`/`recomputed_basis` are unaffected. Add: open-assumption selection (iterate `latest.cases` in order, preconditions then expected, first `basis == assumption` not excluded by a skipped turn) and the question-building prompt data.
- `backend/app/v1/test_design/routes.py:48-66` `_version` (load latest) — reused to fetch the plan for both `/clarify` and `/clarification/*`. New routes follow the same `_require_model()` (line ~38) and `jobs.start(agent_loop.allocate_response_id(), session.session_id, runner)` pattern `create_plan` already uses (no per-feature `jobs.py` here — `test_design` calls `app.utils.jobs` directly, unlike `v1/assistant`).
- `backend/app/v1/test_design/schemas.py` — add the model-output schema for the question (backend-only, mirrors `DraftCase`'s tier, not `contracts/`) and request/response shapes for the new endpoints.
- `backend/tests/test_test_design.py` — existing `fake`/`client`/`ready_session`/`run_plan` fixtures; follow 5.2's edit-test style for the new clarify/answer/skip/list tests.

## Tasks & Acceptance

**Execution:**
- [x] `contracts/src/contracts/models.py` + `__init__.py` -- add `PlanClarificationTurn` -- it's a stored, cross-boundary shape like `ClarificationTurn`
- [x] `backend/app/utils/agent_loop.py` -- add a `plan_clarification` (or similar) mode literal -- lets test_design's clarify call reuse the loop without touching other features' modes
- [x] `backend/app/utils/store.py` -- document the new path in the ownership table comment -- keeps AD-4's table accurate; no behavior change
- [x] `backend/app/v1/test_design/schemas.py` -- add the question-output schema and endpoint request/response shapes
- [x] `backend/app/v1/test_design/plan.py` -- add open-assumption selection and the turn-persistence helpers
- [x] `backend/app/v1/test_design/prompts.py` -- add the clarification prompt parts, mirroring `v1/assistant/prompts.py`'s pattern
- [x] `backend/app/v1/test_design/routes.py` -- add `POST /plans/{tp_id}/clarify`, `POST .../clarification`, `POST .../clarification/{clr_id}/answer`, `POST .../clarification/{clr_id}/skip`, `GET .../clarification`
- [x] `backend/tests/test_test_design.py` -- cover every I/O matrix row

**Acceptance Criteria:**
- Given a plan with an open assumption, when `/clarify` is called, then a job runs and its `job_done` carries a `response_id` for a question grounded in that specific item
- Given a stored response, when persisted via `POST .../clarification`, then a new turn exists keyed by `{tc_id, path}`
- Given an unanswered turn, when answered, then a new plan version is written with that item's `basis: tester_confirmed` (or `observed` if `holds_now()` proves it), and the turn records the answer
- Given an unanswered turn, when skipped, then the item's `basis` is untouched and it's excluded from future `/clarify` selection

## Implementation Notes

Implemented as specified. One correction made during verification, not anticipated in the spec:

`build_answer_edit` originally (as first implemented) set **both** `description` and `value` of the
targeted item to the tester's answer text. That's harmless for a free-text, checkless precondition
(no `value` to begin with), but would silently corrupt a value-bearing check (`text_contains`,
`attribute_equals`, `value_equals`, `url_contains`) by replacing its actual comparison value with a
sentence of prose. Fixed so only `description` takes the tester's wording; `check`/`attribute`/`value`
are always left exactly as the model proposed them — `apply_edit()`'s existing `recomputed_basis`
still lets `holds_now()` override to `observed` when the (unchanged) check now proves true. Added a
direct unit test (`test_answer_preserves_value_bearing_check_instead_of_overwriting_it`) and adjusted
the existing answer test's assertion, since the only value-bearing-check scenario wasn't exercised by
the original test suite.

Also added `expected_version=stored.version` to the answer endpoint's `store.append_version` call
(it was missing a concurrency guard that the general edit endpoint already has) — low-risk given the
project's single-tester scope, but free to add and closes a theoretical lost-update race between
reading the latest version and writing the answer.

Verified: 55/55 `test_test_design.py` tests pass, full backend suite 195 passed/2 skipped (no
failures — the previously-flaky `test_store.py` concurrency test didn't trigger this run), `contracts`
package 32/32 passed, `ruff check` clean on every touched file. All runs done natively in WSL Ubuntu,
since this story's writes hit the same Windows-only `os.open(directory, ...)` fsync limitation noted
in Story 5.2 — unrelated to this story's own logic.

## Spec Change Log

## Review Triage Log
