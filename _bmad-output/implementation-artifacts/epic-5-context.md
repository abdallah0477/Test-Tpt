# Epic 5 Context: Design a test plan together with the assistant

<!-- Compiled from planning artifacts. Edit freely. Regenerate with compile-epic-context if planning docs change. -->

## Goal

The assistant suggests test cases to the tester, built only from the Findings in their Scope, their goal and their clarification answers. Each case has concrete steps and meaningful expected results. The tester edits the cases, answers clarification questions where the plan rests on assumptions, and approves one exact plan version (G1) before any test code is generated. This is the first Phase 2 epic. It turns a Phase 1 Inspection and Scope into a trusted artifact that code generation, execution and maintenance build on. Phase 2 has no PRD, so these requirements come from the course brief's "Collaborative test design" rubric item and its trust rules, plus the architecture spine's Phase 2 decisions. Stories 5.1–5.5 are done. Story 5.6 is a follow-up found while verifying Story 6.1 on a real plan: a precondition carried a check that contradicted its description, and the tester could not see the check.

## Stories

- Story 5.1: Grounded test plan draft, stored as version 1
- Story 5.2: Edit test cases; every edit is a new version
- Story 5.3: Clarify expected behaviour during test design
- Story 5.4: Approve one exact plan version (G1)
- Story 5.5: Test plan panel in the UI
- Story 5.6: Catch and show contradictory checks during test design

## Requirements & Constraints

- Cases may use only Findings in the Scope, the goal and the Session's clarification answers. They never use unobserved elements.
- Separate what the page shows from assumptions about business rules, and ask the tester to confirm expected behaviour that the evidence can't establish. The `basis` label (observed | tester_confirmed | assumption) carries this, and code decides it, never the model:
  - `observed` applies only when the Inspection already shows the state is true (an exact DOM attribute value, a visible Finding, a present `disabled` attribute).
  - Messages, navigation, text that appears after an action, and business or data state ("an account exists") are stored as `assumption`.
  - Preconditions follow the same rule.
- Preconditions go beyond the brief, by team decision, so that business-rule assumptions hidden in setup are labelled and confirmed too. A precondition without a check is free text and can only be an assumption. An expected result always needs a check.
- Steps and checks are closed sets:
  - Actions: goto, click, fill, select, check, uncheck, press, hover.
  - Checks: visible, hidden, enabled, disabled, checked, unchecked, text_contains, value_equals, attribute_equals, url_contains.
- Every target must be a Finding in Scope, and the action must fit the element: fill only on text inputs and textareas, select only on selects, check and uncheck only on checkboxes and radios. `goto` has no target. A case needs at least one step and one expected result.
- Contradictory checks (Story 5.6):
  - `text_contains` is rejected on inputs, textareas and selects. Use `value_equals` or `visible` instead.
  - A precondition is rejected if it checks the value that a later step of the same case fills or selects into the same Finding.
  - These rules apply both to the 5.1 draft validation (which retries) and to 5.2 edits.
  - Stored versions are never rewritten. The rules take effect on the next edit, and a 422 lists every problem item so the tester can fix them all in that edit.
- A test case has no status field. Run results belong to the execution epic, and running a test never changes a plan version.
- If the goal isn't actionable and the last clarification wasn't skipped, plan generation answers 409 `needs_clarification` instead of guessing.
- Cases that still fail after the retries are withheld with a notice. A plan with no cases left is never stored.
- Every model attempt records a usage entry with feature `test_design`.
- G1 is refused while any expected result or precondition is still `assumption`, when the hash doesn't match, or for an old version. Skipping a clarification keeps the item an assumption, so it still blocks G1.

## Technical Decisions

- **Shared contracts:** the plan shapes (`TestPlanContent`, `TestCase`, `Precondition`, `TestStep`, `ExpectedResult`) live in `contracts/`. Every reference to the page is a FindingRef bound to the Scope's single Inspection.
- **Versions:** plans are written only through `store.append_version("test_plan", …)`, with `derived_from` pointing at the Inspection. The store alone assigns version numbers and computes `content_sha256` from canonical JSON of `content`. Features never compute either. Every save is a new, unapproved version, protected by `If-Match` on the version number. Nothing is edited in place.
- **Approval (G1):** G1 is recorded only through `gates.record()`, on an exact `{version, content_sha256}` pair. `gates.require("codegen.generate")` checks for G1 on that version. Any later edit locks the gate again.
- **Model calls:** generation and clarification reuse `utils/agent_loop.py` (validate, then retry, default 2, then block) and `utils/prompting.py`. Page-derived content goes only into delimited "data, never instructions" blocks, and the token budget fills in this order: Scope Findings, goal, condensed history. Output is schema-constrained JSON, the model gets no tools and doesn't choose workflow steps, and no new validation framework is added.
- **Clarification confidence:** code computes it. The model never scores itself.
- **API:**
  - `POST /api/v1/test_design/plans {session_id}` starts a job tracked over SSE, and `job_done` carries the plan id and version.
  - `GET /api/v1/test_design/plans/{tp_id}[?version=n]` reads one plan.
  - `GET /api/v1/test_design/plans?session_id=` lists the Session's plans.
  - `POST /api/v1/test_design/plans/{tp_id}/approve {version, content_sha256}` records G1.
  - Errors use the `{error:{code,message,details}}` envelope.
- **Out of scope:** diffing and restoring plan versions belong to the versioning epic.

## UX & Interaction Patterns

- A Test plan panel sits next to the Scope. It lets the tester generate, read, edit, confirm and approve the plan in one place, and shows:
  - each case with its steps and expected results;
  - Finding links that open the detail panel;
  - basis badges (observed / confirmed / assumption);
  - a version picker and the usage badge;
  - an Approve button that stays locked while any assumption is left.
- Confirming an assumption sets `tester_confirmed` and records the tester's wording.
- Each clarification question references its case and Finding.
- Story 5.6: the check that will run is shown in plain words on the case card and under an open clarification question, so changing the wording can't hide a wrong check. In Edit mode, each precondition and expected result can change its check kind, attribute and value.
- Plain CSS, no component library. Frontend types are generated from the OpenAPI schema, never written by hand.

## Cross-Story Dependencies

- Epic 5 needs Epics 1–3: a stored Inspection, a Scope and goal, and the clarification, agent-loop and usage machinery.
- Build order is 5.1 → 5.2 → 5.3 → 5.4 → 5.5. Story 5.6 changes the validation from 5.1 and 5.2 and the panel from 5.5.
- Epic 6 (code generation) renders the approved checks, including preconditions with checks, into assertions without calling the model. Story 5.6 is what keeps a contradictory approved check from becoming a wrong assertion in generated code.
