---
title: 'Approve a repair and apply it (G5)'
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

**Problem:** A repair must not change anything until the tester approves it, and applying it must not change what the tests mean.

**Approach:** One approve call records G5 and writes a new test_code version that changes only where the page objects point; validation, G3 and the run stay as they are.

## Boundaries & Constraints

**Always:**
- `POST /api/v1/maintenance/repairs/{rep_id}/approve {version, content_sha256}`: records G5 on that exact repair version, passes `gates.require("maintenance.apply")`, applies, returns the new code version. It also records G2 on the new version (the repair diff was its review).
- Changes only: each repaired member's FindingRef and locator; `unchanged` members' FindingRef to the new Inspection; each page's Inspection id (and the top-level `inspection_id`) and `url`. `cases` must be canonical-JSON identical, checked before writing (AD-17).
- A member remembers the plan's original FindingRef (`repaired_from`), and regenerating from the plan keeps the repair instead of going back to the old page.
- The repair must be based on the code's latest version. The new version has no validation or G3.
- Cases flagged for an old address or a lost element are listed as "needs a plan edit"; they are never edited here.

**Never:** Edit steps, checks or plans; validate, run or approve execution automatically; apply an unapproved or changed repair.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Approve | demo repair, checkbox answered | new code version, new locators and addresses, same cases | N/A |
| Stale repair version or hash | | nothing recorded | 409 `content_mismatch` |
| Code moved since the compare | newer code version | nothing written | 409 `code_changed` |
| Nothing to change | all unchanged, same addresses | nothing written | 409 `nothing_to_apply` |
| Applied already | approve again | the same code version, nothing new | 200 |
| Regenerate after repair | same plan | repaired locators kept | N/A |

**Decided by the tester:** a member with no replacement (`missing`, "none", skipped or unanswered) stays in the code on its old FindingRef and locator, marked broken. Static and live checks skip it with a warning, the other members and tests are unaffected, and tests using it fail honestly until the plan is edited. Swapping its locator is refused. A broken member may cite an Inspection other than its page's.

</frozen-after-approval>

## Code Map

- `backend/app/utils/gates.py` -- replace the `maintenance.apply` stub (`_phase2`) with a G5 check like `_require_codegen_generate`; `backend/tests/test_gates.py` expects the stub.
- `contracts/src/contracts/models.py` -- `Member`, `TestCodeContent._consistent` requires each member to cite its page's Inspection; any new field uses `exclude_if` so old hashes hold.
- `backend/app/v1/codegen/build.py:build` -- keeps swapped locators by plan FindingRef; extend the same way for repairs, keeping the repaired pages' Inspection and address.
- `backend/app/v1/codegen/validate.py:check_locators`, `verify.py`, `routes.py` (`swap_locator`, warnings) -- resolve each member's Finding by its own FindingRef.
- `backend/app/v1/maintenance/compare.py` -- looks each member's old Finding up in its page's source Inspection by id; a broken member of a repaired version cites another Inspection, so resolve by the member's own FindingRef (the rescan route's source Inspections too), or comparing a repaired version again fails.
- `backend/app/utils/code_render.py` -- `po.url` drives `open()`. `utils/validation.py` -- run gate reads static and live records.

## Tasks & Acceptance

**Execution:**
- [x] `contracts/src/contracts/models.py` -- `repaired_from` and the broken mark; applied code version recorded on the repair side.
- [x] `backend/app/utils/gates.py` -- G5 requirement.
- [x] `backend/app/v1/maintenance/{apply,routes,schemas}.py` -- approve and apply, cases check.
- [x] `backend/app/v1/codegen/{build,validate,verify,routes}.py` -- keep repairs on regeneration; handle repaired versions.
- [x] `backend/tests/` -- matrix rows; static check and G3 path on an applied version; one-page and two-page code.

**Acceptance Criteria:**
- Given an applied version, when it is statically and live validated on the new pages and G3 approved, then it can run.
- Given code that was never repaired, then its rendering and hashes are unchanged.

## Implementation Notes

- Contracts: `Member.repaired_from` (plan FindingRef) and `Member.broken`, `PageObject.repaired_from` (plan Inspection id), `ValidationRecord.warnings`, `CaseToEdit`, `RepairApplied`; all new stored fields use `exclude_if`, so never-repaired code and old records keep their hashes. `TestCodeContent._consistent` lets only a broken member cite another Inspection; `cited_inspection_ids` lists pages' Inspections plus those.
- `POST /maintenance/repairs/{rep_id}/approve` -> 201 `RepairApplied` (new code VersionRef + hash, `needs_plan_edit`), 200 the same record when that version was applied already. Order: 404 -> applied-already/`repair_applied` -> `content_mismatch` (not latest version or hash) -> `code_changed` -> `nothing_to_apply`/cases check -> G5 -> `gates.require("maintenance.apply")` -> append code (expected_version) -> G2 -> `applied.json` beside the repair. Once applied, answers and rescans of that repair are 409 `repair_applied`.
- `nothing_to_apply`: no page address, member locator or broken mark would change (moving Inspection ids alone is not a change).
- A swapped locator survives a repair when the resolution keeps it. Regeneration keeps members by `repaired_from or finding` and repaired pages' new Inspection/address; a target newly planned on a repaired page is added broken on its plan FindingRef until a rescan repairs it. Class/module names stay those of the plan's pages.
- Broken members: skipped by static/live checks with a `broken_member` warning (record `warnings`, and `CodeWarning`), not sent to the Runner, refused by locator swap (409 `member_broken`), still rendered (tests using them fail honestly).
- Frontend types are not regenerated here (8.6).

- Verified 2026-12-14 (Apple M5, Docker Desktop): backend 506 passed, 2 skipped, contracts 39, ruff clean, natively and in Linux Docker; Runner 78 passed in the runner image. Real containers on a throwaway data folder: demo code v1 ran 3/3 on the original site; rescan + compare gave sign-in and log-out `changed`, Remember me `ambiguous`, forgot-password `missing`, username/password `unchanged`; answered Remember me (30 days), approved (G5) -> code v2 with identical cases; approve again 200 same version; answer after apply 409 `repair_applied`; v2 static and live passed with a `broken_member` warning; G3 and run on the modified site: tc_2, tc_3 passed, tc_1 failed honestly (forgot-password link gone).

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- Backend, contracts and Runner tests plus `ruff check` in Linux Docker -- expected: all pass.

**Manual checks (if no CLI):**
- Real containers on a data copy: repair demo code, validate, verify, G3, run.
