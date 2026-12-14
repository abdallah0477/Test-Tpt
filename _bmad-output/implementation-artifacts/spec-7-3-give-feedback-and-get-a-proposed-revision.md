---
title: 'Story 7.3: Give feedback and get a proposed revision'
type: 'feature'
created: '2026-12-14'
status: 'done'
route: 'dispatch'
review_loop_iteration: 0
baseline_commit: '0a31c8c'
context: ['{project-root}/_bmad-output/implementation-artifacts/epic-7-context.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** A wrong test can only be fixed by hand; the tester can't tell the assistant what was wrong with a result.

**Approach:** The tester comments on one test of a run; the local model proposes a revised version of that one case, which the tester accepts or discards.

## Boundaries & Constraints

**Always:**
- `POST /api/v1/execution/runs/{run}/feedback {tc_id, text}` appends to `feedback.jsonl`; a GET returns it. Any finished test can be commented on.
- `POST /api/v1/test_design/plans/{tp_id}/revise {run_id, tc_id}` needs feedback for that run and case, and runs the agent loop with the latest plan's version of the case, its result, all that feedback and the plan's Findings, as data blocks. Long messages and stacks are truncated. 5.1's rules validate the draft; each attempt has a usage record.
- Valid feedback always gets a proposal. When the failure looks like a fault in the application, the proposal carries that warning; the run's result is never altered.
- A proposal may not remove a precondition or expected result, or change its target or check kind (decided with the tester); such a draft is retried, then withheld. It may change values and steps and add checks. Only the tester removes a check, in the editor.
- The proposal is stored beside the plan (survives reload) with each changed, added and removed step and check marked. One open proposal per case; a new one replaces it.
- Accept (`If-Match`: plan version) saves a new plan version through 5.2's rules. Every changed or new precondition or expected result is `assumption`, even if it looks true; unchanged ones keep their basis. Discard stores nothing in the plan.
- If the plan moved on since the run, the latest case is revised and the proposal says so; a deleted case is refused.
- Nothing is revised without feedback, and a run never changes a plan by itself.

**Never:** UI (7.5); run or approve anything; change other cases.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|---|---|---|---|
| Wrong value | feedback on a failed test | proposal with that change marked | N/A |
| Real app failure | feedback says it is a bug | proposal with an application-fault warning | N/A |
| Drops a check | draft removes or weakens one | retried, then withheld | no proposal |
| No feedback | revise | nothing runs | 409 |
| Accept | open proposal | new version, changes are assumptions | stale: 409 |
| Invalid draft | breaks 5.1 rules | retried, then withheld | no proposal |
| Case deleted | later plan | no proposal | 409 |

</frozen-after-approval>

## Code Map

- `backend/app/utils/agent_loop.py` -- `run` 357; output fields are `Claim` lists; structured output is not persisted, so store the proposal. `AssistantResponse.mode` is a closed Literal (`contracts/models.py` ~750).
- `backend/app/v1/test_design/{routes,plan,schemas,prompts}.py` -- `case_problems` 279, `to_case` 222, `apply_edit` 494, `recomputed_basis` 378 (holds-now wins: override on accept), `_clarify_scope` 105, `_require_fits` 91, job pattern 207-247, `DraftCase` 108.
- `backend/app/v1/execution/` -- feedback routes; `utils/store.append_jsonl`. test_design reads `run.json`, `request.json`, `feedback.jsonl` through `store`, not by import. Run → code version → `content.tp_id`.
- `utils/code_render.py` 242-263 -- `failed_at` sentences (1-based).

## Tasks & Acceptance

**Execution:**
- [x] `contracts/`, `backend/` -- feedback, revise, accept, discard; pytest per matrix row.
- [x] One live run of revise with the local model; frontend types; `ARCHITECTURE-SPINE.md`.

**Acceptance Criteria:**
- Given a failed test and feedback, when the proposal is accepted, then the plan needs G1 again before code, G2 and G3.

## Implementation Notes

- Endpoints added beyond the spec's two: `GET /plans/{tp_id}/proposals`, `POST /plans/{tp_id}/proposals/{response_id}/accept|discard`, `GET /execution/runs/{run}/feedback`. A proposal is named by its `response_id`.
- Rules are in `v1/test_design/revise.py`. A revision keeps the case's title and purpose, and keeps existing checks at their positions (added ones last).
- Accept is also refused (409 `proposal_outdated`) when the case changed after the proposal was made.
- A proposal that changes nothing is stored; accepting it writes no version.
- Live run (2026-12-14, qwen3:4b, direct API, seeded run records): wrong value and changed password produced the marked change; "it is a bug" produced the warning and an unchanged case; "remove the URL check" took 3 attempts and ended in an unchanged case with no removal. In the step-change scenario the model ignored the request to add a Sign in visibility check.

- Independent check: backend and contracts 431 passed, 2 skipped, ruff clean; runner 65 passed; frontend 97 passed, lint and `tsc -b` clean; diff reviewed. Real containers on a copy of `data/`: G3, run, feedback, revise, accept (needs G1 again).
- Fixed during that check: a wrong-test-data comment produced a false application-fault warning; the revision instructions now separate test mistakes from website faults, confirmed live for both.

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- backend and contracts in Linux Docker: `uv run pytest -q`, `uv run ruff check . ../contracts`
- `frontend` (types only): `npm test`, `npm run lint`, `npx tsc -b`
