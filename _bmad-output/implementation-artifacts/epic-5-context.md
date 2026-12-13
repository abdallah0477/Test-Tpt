# Epic 5 Context: Design a test plan together with the assistant

<!-- Compiled from planning artifacts. Edit freely. Regenerate with compile-epic-context if planning docs change. -->

## Goal

The tester gets suggested test cases that are grounded in the Findings in their Scope and in their own stated requirements, each with concrete actions and meaningful expected results. The tester can edit cases, answer clarification questions when the plan rests on assumptions, and must approve one exact plan version (G1) before any test code is generated. This is the first Phase 2 epic: it turns an Inspection and a Scope (Phase 1) into an artifact that later phases (code generation, execution, maintenance) can safely build on. No PRD section exists yet for Phase 2 — this epic's requirements come from the epics document's own requirements inventory and self-check against the course brief, plus the architecture spine's P2 decisions.

## Stories

- Story 5.1: Grounded test plan draft, stored as version 1
- Story 5.2: Edit test cases; every edit is a new version
- Story 5.3: Clarify expected behaviour during test design
- Story 5.4: Approve one exact plan version (G1)
- Story 5.5: Test plan panel in the UI

## Requirements & Constraints

- Test cases must be suggested from the tester's Scope, goal, and clarification answers — never from elements outside the Scope or outside what was actually observed.
- Every test case needs at least one step and one expected result; cases that fail validation after retries are withheld (same pattern as the grounded-summary feature), and a plan with zero surviving cases is never stored.
- A test case has no status field. Review happens only through editing and plan approval; run results belong to a later epic (test execution), so running a test must never change a plan version.
- Step actions are a closed set: goto, click, fill, select, check, uncheck, press, hover. Checks are a closed set: visible, hidden, enabled, disabled, checked, unchecked, text_contains, value_equals, attribute_equals, url_contains. No open-ended actions or checks.
- Every step target and expected-result target must be a Finding in Scope, and the action must fit the element kind (fill only on text inputs/textareas, select only on selects, check/uncheck only on checkboxes/radios; goto has no target).
- `basis` (observed | tester_confirmed | assumption) is decided by code, never by the model. `observed` applies only when the Inspection already shows the state is true (e.g., an exact DOM attribute value, a visible Finding, a present `disabled` attribute). Anything else — messages, navigation, post-action text — defaults to `assumption` until the tester confirms it. The same rule applies to preconditions (page URL or a field's observed state can be `observed`; business/data state like "an account exists" is always `assumption`).
- Preconditions were added beyond the course brief (by team decision) so that hidden business-rule assumptions in setup get labelled and confirmed the same way expected results are.
- If the goal isn't actionable and the last clarification wasn't skipped, plan generation must refuse (409 `needs_clarification`) rather than guess.
- Every model attempt for this feature records a usage entry tagged with feature `test_design`.

## Technical Decisions

- **Contracts added in this epic:** `TestPlanContent {inspection_id, goal, cases}`, `TestCase {tc_id, title, purpose, preconditions, steps, expected}`, `Precondition {description, basis}`, `TestStep {action, target: FindingRef|null, value}`, `ExpectedResult {target: FindingRef|null, description, check, value, basis}`. These live in the shared `contracts/` package since they cross the Runner/versioning boundary.
- **Versioning (AD-5):** test plans are stored via `store.append_version("test_plan", tp_id, content, derived_from, created_by)`. The store alone assigns the version number and computes `content_sha256` from canonical JSON of `content`; features never compute either. Every edit (Story 5.2) creates a new, unapproved version — there is no in-place mutation.
- **Approval gating (AD-6):** `codegen.generate` requires G1 on a specific test_plan version with no expected result left as `assumption`. G1 is recorded via `gates.record()` and must match an exact `{version, content_sha256}` pair — a stale version or mismatched hash is refused. Any later edit creates a new unapproved version, re-locking the gate. `gates.require("codegen.generate")` should exist in this epic but is expected to fail closed since codegen itself isn't built yet.
- **Agent loop reuse (AD-7, AD-10):** plan generation and clarification both run through the existing `utils/agent_loop.py` (validate → retry default 2 → block) and `utils/prompting.py` (page-derived content only in delimited data blocks, token budget: Scope Findings, then goal, then condensed history). No new validation framework — this epic is a new caller of the Phase 1 loop.
- **API shape:** `POST /api/v1/test_design/plans {session_id}` kicks off generation as an SSE-tracked job; `GET /api/v1/test_design/plans/{tp_id}` (optionally `?version=n`) and `GET /api/v1/test_design/plans?session_id=` read plans; `POST /api/v1/test_design/plans/{tp_id}/approve {version, content_sha256}` records G1.
- **Diff/restore of plan versions is explicitly out of scope for this epic** — it belongs to the later versioning epic, even though AD-5's envelope already supports it.
- **FindingRef-only targeting:** every reference from a test case back to the page is a FindingRef bound to the Scope's single Inspection — consistent with how Epic 3's grounded summary links evidence.

## Cross-Story Dependencies

- Epic 5 depends on Epics 1–3: it needs a stored Inspection (Epic 1), a Scope and goal (Epic 2), and the clarification/agent-loop machinery (Epic 3). No later epic is required by Epic 5.
- Build order within the epic is sequential: 5.1 (draft/v1) → 5.2 (editing) → 5.3 (clarification during design) → 5.4 (G1 approval) → 5.5 (UI panel tying all of it together). Later epics (code generation, execution, maintenance) depend on Epic 5's G1-approved plan but are not part of this epic.
