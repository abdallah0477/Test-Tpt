# Epic 6 Context: Generate and review Page Object Model tests

<!-- Compiled from planning artifacts. Edit freely. Regenerate with compile-epic-context if planning docs change. -->

## Goal

The tester turns one G1-approved test plan version into executable Playwright tests built on Page Object Model classes. Code is rendered from templates (no model call) and checked before anything runs: syntax, lint, an import allowlist, and locators against both the stored Inspection and the live page. When an approved check can't be turned into code, the tester is asked for the missing detail. The tester can swap a locator, then approves one exact code version (G2). A workflow spanning several pages must be testable as one plan, from drafting through code and live verification.

## Stories

- Story 6.1: Generate Page Object code from an approved plan version (done)
- Story 6.2: Clarify checks that can't be turned into code (done)
- Story 6.3: Static validation of generated code (done)
- Story 6.4: Live locator verification in the Runner (done)
- Story 6.5: Swap a locator and approve the code (G2) (done)
- Story 6.6: Code review panel in the UI (done)
- Story 6.7: Plan a test across several pages (done)
- Story 6.8: Generate and verify code across several pages (next)

## Requirements & Constraints

- No model call in generation, not-renderable clarification, validation or review.
- Test intent is preserved: no check is dropped or weakened. Locator swaps leave `cases` canonical-JSON identical; changed steps or checks mean a new plan version that needs G1 again.
- Page content is data. Actions target exactly one element. No XPath or positional selectors.
- Every new plan or code version is unapproved. G2 requires the latest code version, a matching hash, and that version's latest static and live records both passed. Running tests (G3/G4) is out of scope.
- Browser time is labelled and shown apart from model time.

### Multi-page code (6.8)

- One page class per Inspection. Only the start page is opened with `open()`; later pages are reached by the approved steps.
- Static validation checks every member against its own Inspection. Running will need G0 for every origin used.
- Live verify: the Runner checks each page it can load by address, and never clicks or submits to reach a page. For a page that loading the address doesn't reproduce, the tester navigates there by hand and verifies the current page.
- The live record passes only when every member of every page matched exactly one element.
- Plans and code stored before must still open, keep their content hashes and approvals, and behave as one-page plans.
- Until 6.8 lands, generating from a multi-page plan is refused (API and UI); 6.8 lifts that and leaves one-page output unchanged.

## Technical Decisions

- Features never import each other; they share through stored artifacts and `utils/`. `v1/session` alone writes `session.json`; `v1/test_design` writes plans; `v1/codegen` writes code and `validation.jsonl`. Only `utils/gates` touches approvals, only `utils/runner_client` talks to the Runner, and the backend never imports Playwright.
- Shapes that are stored or cross the Runner boundary live in `contracts/`. Findings are referenced outside their Inspection only as `{inspection_id, finding_id}`, since `f_001` repeats across Inspections.
- Versions are append-only; the hash covers canonical JSON of `content`. New optional content fields must be omitted from stored JSON at their default (as `Member.swapped` and `more_inspection_ids` are) so old hashes and approvals hold.
- A plan keeps `inspection_id` as the start page plus ordered `more_inspection_ids`; a precondition with a check targets the start page or is untargeted. Code content still assumes one page: a single `inspection_id` and exactly one page object.
- The Runner keeps one long-lived inspection context per Session, so manual login and hand navigation persist there, and the newest open tab can be captured without navigating (as "Inspect current page" does). It runs one job at a time and aborts requests outside the G0-approved origins. A blocked top-level navigation is offered to the tester for approval, after which they repeat it. Test runs get fresh contexts.
- `.py` files are rendered from content and never the source of truth; generated code imports only `pytest`, `playwright.sync_api`, `re` and its page modules, emits no fixtures, and is never imported or executed by the backend.

### Codegen behaviour to preserve

- API under `/api/v1/codegen`: generate (needs G1), `validate`, `verify` (job with `vfy_` id; `job_done` does not mean passed), `validation`, member swap (with `If-Match`), `approve`. One code artifact per plan.
- Members are addressed by name alone in the swap route, so names must stay unambiguous across page classes.
- Swaps survive regeneration, matched by the same FindingRef.
- Live verify requires G0 for the Inspection's `final_url`; validation readers take the latest appended record of each kind. A redirected page passes if all members still match.
- Open design point: how one live record is assembled from several load-by-address and current-page checks is not yet decided.
- Test the backend in Linux/Docker; native Windows hits a pre-existing `PermissionError` in the store.

## UX & Interaction Patterns

- The Code panel sits directly below the Test plan panel: version picker, read-only file tabs, members table (Finding link, locator, stored and live counts, swap dropdown), Validate, Verify on page, problems linked to file and line, Approve locked until both checks pass.
- Generate is enabled only when the latest plan version is approved; a not-renderable refusal starts clarification in the plan panel. Approval and unrenderable state come from the API, so they survive reload.
- Finding mentions are clickable links with no dangling ones; a Finding on another page must link to it and switch page.
- UI types are generated (`npm run gen:types`), never hand-edited (on Windows, revert any `frontend: file:../..` dependency it adds under `tools/typegen`). Plain CSS, no component library.

## Cross-Story Dependencies

- Depends on Epics 1 to 5: inspection, manual login, Scope, clarification, G0, plan drafting, editing and G1.
- 6.8 builds on 6.1 to 6.6 (codegen) and 6.7 (multi-page plans, hand navigation, current-page capture, origin approval), and must land before Epic 7 (execution). Repairs, and diff or restore of versions, belong to later epics.
