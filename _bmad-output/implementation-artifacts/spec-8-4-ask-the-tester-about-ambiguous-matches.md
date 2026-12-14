---
title: 'Ask the tester about ambiguous matches'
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

**Problem:** When more than one element could be the old one, guessing would silently change what a test does.

**Approach:** Each `ambiguous` member is a question with the candidates side by side; the tester's answer is saved as a new repair version.

## Boundaries & Constraints

**Always:**
- `POST /api/v1/maintenance/repairs/{rep_id}/answers` with `If-Match` (latest version) and `{member, choice: <FindingRef> | "none" | "skip"}` appends a new version and returns it.
- A choice must be one of that member's candidates with a unique locator. "none" means the old element isn't there. "skip" and no answer leave it unrepaired. An answer can be changed until the repair is applied.
- The member keeps status `ambiguous`; the answer is a separate field, so the evidence and how it was decided stay visible. The repair response lists, per unrepaired member, the tests still affected.
- Each candidate in the response can be shown with its crop (`/api/v1/inspection/{id}/crops/{finding_id}`), and so can the old element.

**Never:** Preselect an answer; answer from a model; change statuses, scores or candidates.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Pick a candidate | demo "Remember me" | new version, member resolved to it with its locator | N/A |
| None / skip | | new version, member unrepaired, its tests listed | N/A |
| Not a candidate, or unknown member | | nothing stored | 422 `bad_choice`, 404 `member_not_found` |
| Stale `If-Match` | two tabs | nothing stored | 409 |
| Same answer again | | no new version | 200 |

**Decided by the tester:** the tester can also answer "none" on a `changed` member ("not the same element"), which leaves it unrepaired. `unchanged` and `missing` members take no answer.

</frozen-after-approval>

## Code Map

- `backend/app/v1/maintenance/` (8.2) and the repair models in `contracts`.
- `backend/app/v1/codegen/routes.py` -- `_parse_if_match`, `_version_conflict`, `swap_locator` as the new-version-from-latest pattern (move shared helpers to `utils/`).
- `backend/app/utils/store.py:append_version` -- `expected_version`.

## Tasks & Acceptance

**Execution:**
- [x] `contracts/src/contracts/models.py` -- answer field on the repair member.
- [x] `backend/app/v1/maintenance/{routes,schemas,compare}.py` -- answers route and unrepaired/affected summary.
- [x] `backend/tests/test_maintenance.py` -- matrix rows.

**Acceptance Criteria:**
- Given an unanswered ambiguous member, then the repair names it and its tests as still affected.

## Implementation Notes

- `RepairMember.answer: RepairAnswer | None` (`choice`: FindingRef | "none" | "skip"; `locator`: the chosen candidate's unique locator). `contracts.models.answer_problem()` holds the choice rules; the model validator re-checks them. `RepairMember.resolution()` is what the member points at once answers count (for 8.5).
- `changed` members: "none" or their own matched candidate (to take a "none" back); "skip" and other elements are `bad_choice`. `unchanged`/`missing` members are `bad_choice` too.
- New version: 201, `created_by` "tester", `derived_from` = previous repair version + the code/Inspection refs. Same answer again: 200 with the latest version. Refusal order: 428/400 If-Match, 404 `repair_not_found`, 409 `version_conflict` (`details.latest_version`), 404 `member_not_found` / 422 `member_name_ambiguous`, 422 `bad_choice`.
- `RepairVersion.unrepaired` (response only): `{member "Page.name", status, answer, affected}` per member whose `resolution()` is None (includes `missing`).
- `_parse_if_match`/`_version_conflict` moved to `app/utils/versioning.py`; codegen and test_design use it (messages unchanged).
- Not done here: refusing answers once a repair is applied is left to 8.5 (no apply exists yet). A new rescan of the same code version appends a fresh, unanswered comparison. Frontend types are not regenerated (8.6).

- Verified 2026-12-14 natively on macOS (Docker not installed yet): backend 491 passed, 2 skipped; contracts 39 passed; ruff clean.

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- Backend and contracts tests plus `ruff check` in Linux Docker -- expected: all pass.
