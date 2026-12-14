---
title: 'Explain each proposed match'
type: 'feature'
created: '2026-12-14'
status: 'done'
baseline_commit: 'NO_VCS'
route: 'dispatch'
review_loop_iteration: 0
context: ['{project-root}/_bmad-output/implementation-artifacts/epic-8-context.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** A table of attributes and scores is slow to judge.

**Approach:** For each `changed` or `ambiguous` member the local model writes a short explanation from the code-built evidence, validated like every grounded answer. It never decides anything.

## Boundaries & Constraints

**Always:**
- One model run per member through `agent_loop` (validate, retry, block). Data blocks: the old element, the scored candidates, and their differences. The instructions say which page is old and which new.
- It may cite only those elements and exact attribute values. Failing claims are withheld as usual.
- Explanations are stored beside the repair (`artifacts/repair/{rep_id}/explanations.json`), keyed by member, not as repair versions, so they never change what is approved.
- A blocked or unavailable model leaves the member with its evidence and a plain note; the repair stays fully usable.
- Every attempt is a usage record (`feature: "maintenance"`) and each explanation carries its badge.
- Runs as a job with progress over SSE; results appear one member at a time.

**Never:** Let the model pick, reorder, rescore or hide a candidate, or change a status; block answering or approval on an explanation.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Flagged members | demo repair | one explanation per changed/ambiguous member, none for others | N/A |
| Cites an element not given, or a wrong value | model output | retried, then that claim withheld | withheld notice |
| Model down | Ollama unreachable | evidence intact, note "no explanation" | job finishes, no 500 |
| Already explained | ask again | stored explanation returned, no new call | N/A |

**Decided by the tester:** explanations are written automatically after a compare: the compare call's client starts the explain job itself (no button needed); the panel shows them one by one and stays usable.

</frozen-after-approval>

## Code Map

- `backend/app/utils/agent_loop.py` -- `run(...)` with `LoopScope(old, only=True, more=[new candidates])` gives page-unique ids; `AssistantResponse.mode` is a `Literal`, add a repair value there and in `contracts`.
- `backend/app/utils/prompting.py` -- `PromptParts.extra`, `data_block`. `backend/app/utils/jobs.py`, `events.py`.
- `backend/app/v1/test_design/routes.py:revise_case`, `revise.py` -- job pattern, model-unavailable handling, stored-beside-the-artifact proposals. Don't import it.
- `backend/app/v1/maintenance/` (8.2).

## Tasks & Acceptance

**Execution:**
- [x] `contracts/src/contracts/models.py` -- explanation record and response mode.
- [x] `backend/app/v1/maintenance/{explain,prompts,routes,schemas}.py` -- `POST /api/v1/maintenance/repairs/{rep_id}/explain {member?}` (202 job), events route, explanations in the repair response.
- [x] `backend/tests/test_maintenance_explain.py` -- matrix rows with a fake model client.

**Acceptance Criteria:**
- Given any model output, then the repair's members, candidates, scores and statuses are byte-identical before and after.

## Implementation Notes

- Verified 2026-12-14 on macOS (Apple M5; Docker not yet installed, so tests ran natively, not in Linux Docker): backend 473 passed, 2 skipped; contracts 38 passed; ruff clean. Real run with `qwen3:4b-instruct-2507-q4_K_M` on the GPU: 3 flagged members explained and grounded in 23 s, 5 attempts all `maintenance`, repair `v1.json` byte-identical.
- A fully `blocked` explanation is stored and reused (no force-retry); only `unavailable` ones are retried. The model sees the top 5 candidates; the count of the rest is stated.

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- Backend and contracts tests plus `ruff check` in Linux Docker -- expected: all pass.

**Manual checks (if no CLI):**
- One real explain run with Ollama on the demo repair: text is sensible and grounded.
