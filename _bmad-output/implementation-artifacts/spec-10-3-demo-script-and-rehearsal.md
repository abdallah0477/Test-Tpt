---
title: 'Demo script and rehearsal'
type: 'docs'
created: '2026-12-15'
status: 'draft'
baseline_commit: 'NO_VCS'
route: 'dispatch'
review_loop_iteration: 0
context: ['{project-root}/_bmad-output/implementation-artifacts/epic-10-context.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** `docs/demo-script.md` is the 5-minute Phase 1 script. Nothing guides the Phase 2 discussion, which runs on a site we didn't build. No recording or Phase 2 submission folder exists.

**Approach:** Rewrite the demo script for the brief's full required sequence plus the creative bonus. Rehearse it on a clean setup, then on a site we didn't build. Record a short end-to-end run, and assemble `phase2-submission/` in the shape of the Phase 1 package.

## Boundaries & Constraints

**Always:**
- `docs/demo-script.md` opens with a checklist table: each brief step → script section → what to click → what to point at → expected result. Every step of the brief appears exactly once:
  1. inspect the page (G0, live view, Findings, locators)
  2. review and approve test cases (draft, clarification of an `assumption`, edit, G1)
  3. review generated code (page objects, members, rendered `.py`, static and live validation, G2)
  4. approve execution (G3)
  5. inspect results (pass/fail, screenshot, failure details, model time vs browser time)
  6. provide feedback
  7. revise and rerun (proposal → accept → new versions → approvals → run)
  8. rescan the modified site (G0 for the new origin if needed)
  9. identify a locator change (with its explanation)
  10. approve a proposed repair (G5), then validate, G3 and rerun the affected test
  11. an ambiguous change where the assistant asks ("Remember me")
  12. a difference between artifact versions (code v1→v2 shows the repaired lines)
  13. restore an earlier version (new version, unapproved)
  14. usage: per-call tokens and time, session and per-page averages, reused vs fresh
- The main path uses the demo site, because it is the only site with a modified version under our control. A "Running it on the instructor's site" section covers how to pick a goal and Scope there, what to expect when the modified pages differ in other ways, and what to say when the assistant asks instead of repairing.
- A "Creative bonus" section says what we added, the problem it solves, and how to see it work in about one minute (see the decisions below).
- A "Code defense" cheat sheet links the design document's "Where each part lives" and "How to read a generated test". It names the one file to open for each question likely in the discussion: gates (`utils/gates.py`), validation (`utils/validation.py`, `v1/codegen/validate.py`, `v1/codegen/verify.py`), matching (`v1/maintenance/matching.py`, `compare.py`), the agent loop (`utils/agent_loop.py`), and the Runner sandbox (`docker-compose.yml`, `runner/app/job_conftest.py`).
- An "If something goes wrong live" section, updated for Phase 2: model slow or unreachable, a 409 after a stale tab, an origin not approved, a run refused for no login.
- **Rehearsal 1, clean setup:** a fresh copy without `data/`, `-p tptdemo`, the README only, the whole script start to finish, each step timed.
- **Rehearsal 2, a site we didn't build:** steps 1–7 and 12–14 on https://automationexercise.com/ (it has no modified version). Steps 8–11 on the demo site only (see the decisions below).
- Each rehearsal adds a dated "Rehearsal notes" entry to the script: durations, what went wrong, and what changed in the script. A real product bug is reported to the human and not fixed inside this story.
- Recording: a short end-to-end run of the script on the demo site, model warm, no personal data on screen, saved as `phase2-submission/demo-recording.mp4`.
- `phase2-submission/` mirrors `phase1-submission/`: `README.md`, `SUBMISSION.md` (each item of the brief's Phase 2 "What to submit" list → file), `config.toml`, `docker-compose.yml`, `.env.example`, `docs/` (including `docs/evidence/`), the recording, and `source-code.zip`. The zip is built from a clean copy without `data/`, `.env`, `node_modules`, `.venv`, `__pycache__` and `phase1-submission*`, and then checked for secrets with 10.2's scan. `phase1-submission/` is left untouched.

**Ask First:** any change outside `docs/demo-script.md`, `phase2-submission/` and the README's link to them.

**Never:** stage a result (for example editing data so a step "works"); show real credentials; run rehearsals on the real `data/`.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Clean rehearsal | fresh copy, README only | all 14 steps pass on the demo site | failure logged in notes, script fixed or bug reported |
| External site | automationexercise | steps 1–7, 12–14 work | site-specific trouble goes to "instructor's site" tips |
| Model answer differs | rerun of a step | script says "wording varies", shows what to point at | N/A |
| Package check | `phase2-submission/` | every SUBMISSION.md link resolves, scan clean | missing file named |

**Decided by the tester:**
- The creative bonus presents all four features, each with what it is, the problem it solves, and how to see it in about one minute: (1) the embedded live browser view, (2) signing in by hand in that view and reusing the login for runs without the assistant seeing a password, (3) evidence-grounded explanations of each proposed repair, (4) tests that span several pages. The section says plainly that a visible browser is required by the brief, and that the bonus is what we built on top of it.
- The tester runs both rehearsals and records the video. This story delivers the script, a "Rehearsal notes" template with one row per step (duration, what went wrong, what changed), and `phase2-submission/` with a marked place for `demo-recording.mp4`. The notes are filled in from what the tester reports, and the story is done when the tester confirms the rehearsals and the recording.
- Maintenance steps 8–11 are rehearsed on the demo site only; the "instructor's site" section gives tips for them.

</frozen-after-approval>

## Code Map

- `docs/demo-script.md` -- rewritten; the Phase 1 version stays in `phase1-submission/docs/`.
- `demo-site/README.md` -- goal text, account, differences (source for steps 8–11).
- `frontend/src/features/*/` panel names (`TestPlanPanel`, `CodePanel`, `RunPanel`, `MaintenancePanel`, `HistoryPanel`, `UsagePanel`), and `shell/BrowserView.tsx` -- labels to quote. Read only.
- `phase1-submission/SUBMISSION.md` -- template for the Phase 2 version.
- `README.md` -- link to the demo script and the submission folder.

## Tasks & Acceptance

**Execution:**
- [ ] `docs/demo-script.md` -- write the checklist, sections, bonus and cheat sheet.
- [ ] Rehearsal notes template in the script; the tester runs rehearsal 1 (clean) and rehearsal 2 (external site) and reports, and the notes are filled in from that.
- [ ] The tester records the video; it is placed at `phase2-submission/demo-recording.mp4`.
- [ ] `phase2-submission/` with `SUBMISSION.md` and `source-code.zip`, then the scan.
- [ ] Tear down `tptdemo` (`down -v`) and delete the copies.

**Acceptance Criteria:**
- Given the checklist, when it is compared with the brief's "Required demonstration sequence", then every phrase of the brief maps to one row.
- Given `phase2-submission/SUBMISSION.md`, then each item of the brief's Phase 2 "What to submit" list names a file that exists.

## Spec Change Log

## Verification

**Manual checks:**
- Both rehearsals completed and logged. The recording plays and shows steps 1–14. The submission scan is clean.
