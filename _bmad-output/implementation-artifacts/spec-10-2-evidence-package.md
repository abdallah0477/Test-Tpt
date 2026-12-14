---
title: 'Evidence package'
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

**Problem:** The brief asks for approved test cases, generated code, run evidence and model usage logs. None of that exists outside a live `data/` folder, and the only samples (`docs/samples/`) are from Phase 1.

**Approach:** Run the real system on a fresh data folder against https://automationexercise.com/ and the demo site. Export each session through the public API with a small script, scrub it, check that it holds no secrets, and save it as a readable folder with an index for the grader.

## Boundaries & Constraints

**Always:**
- Layout (`docs/evidence/`, linked from README and copied into `phase2-submission/` by 10.3):
  ```text
  docs/evidence/README.md                 index: brief item / rubric row -> file, and how it was produced
  docs/evidence/{automationexercise,demo-site}/
    session.json, approvals.json                 goal, scope, every gate with its target version and hash
    inspections/{ins}/inspection.json, screenshot.png
    test-plan/v{n}.json, clarifications.json, proposals.json
    test-code/v{n}/content.json, v{n}/*.py, validation.json
    runs/{run}/run.json, feedback.json, screenshots/{tc}.png
    repairs/{rep}/v{n}.json                      demo site only, with explanations and answers
    versions/{kind}-{id}.json, {kind}-{id}-v{a}-v{b}.diff   version list and text diffs, incl. the restore
    usage/model_calls.json, usage-summary.json   export + per-call and averages from GET /usage/{ses}
  ```
- **automationexercise.com run:** a page we did not build. Inspect the login page (and the products/search page if the plan uses it) → goal and Scope → plan draft with at least one clarification → G1 → code → static and live validation → G2 → G3 run → feedback on one case → accepted revision → new plan and code versions → approved rerun. No account: test what a visitor sees (for example a wrong login shows the error message, or a product search shows results).
- **Demo-site run:** the HANDOFF Epic 8 flow on `original/login.html` and `success.html`, with the made-up account. Run passes → rescan `/modified/` → `changed` button and log-out, `ambiguous` "Remember me" answered by the tester, `missing` forgot-password link → G5 → validation → G3 → rerun of the affected test. Then a code diff v1→v2 and a restore (v1 restored as v3, unapproved).
- Both runs happen in real containers with `-p tptev` and a temp data folder mounted over `/app/data`. Afterwards `down -v` and delete the folder. Never the real `data/`.
- Export through the public API (`GET` endpoints listed in the context). JSON is pretty-printed with sorted keys, and the rendered `.py` comes from the `files` of `codegen/code/{code}`. One exception: no endpoint lists every gate (G0 origins, G4, G5), so `approvals.json` is the session's `approvals.jsonl` read from the temp data folder. It holds only gates, targets, hashes and times.
- Scrubbing: no Playwright traces (`traces/*.zip`, see the decisions below). No `.env`, no Runner exchange files, no raw `data/` copy. Screenshots are checked by eye for personal or account data. After export, a scan of every text file for `cookie`, `set-cookie`, `storage_state`, `localStorage`, `authorization`, `bearer`, `api_key`, `GROQ`, `gsk_`, `sessionid`, `csrftoken` must come back empty (the README's own wording excepted), and only `.json .py .png .diff .md` files may be present.
- `docs/evidence/README.md` explains in plain words what each folder shows, which gate approved which version (version number + short hash), and where to look for: a failing check kept visible, a clarification, the reused vs fresh calls, and model time vs browser time.

**Ask First:** any change under `backend/app`, `runner/`, `frontend/src`, `contracts/`. If a run shows a real bug, stop and report it. Don't work around it.

**Never:** edit exported files by hand (beyond deleting excluded files); use a personal account; weaken a check to get a pass.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Export a session | backend URL + session id | folder as above | script stops on any non-2xx, names the endpoint |
| Scan finds a hit | e.g. `csrftoken` in a run message | export marked failed, file named | fix the cause or exclude the file; never hand-edit |
| Failing test in a run | real failure | kept in evidence with its failure details | N/A |
| automationexercise slow or ads | third-party origins | blocked by the allowlist; noted in README | rerun once, else record it as a limitation |

**Decided by the tester:** the automationexercise.com test covers visitor-only checks (no account, no sign-in), for example a wrong login shows the error and a product search shows results.

**Decided (technical defaults, tester approved the specs):** no Playwright traces go into the package (screenshots and failure details only). The evidence lives in `docs/evidence/` and is copied into `phase2-submission/` at the end.

</frozen-after-approval>

## Code Map

- `backend/scripts/export_evidence.py` (new, stdlib `urllib`, not app code) -- `--backend http://127.0.0.1:8000 --data <temp data dir> --session ses_… --out docs/evidence/<name>`; walks the read endpoints, writes the layout, runs the scan, and exits non-zero on a hit.
- `backend/app/v1/*/routes.py` -- read-only reference for the endpoints. No change.
- `runner/app/job_conftest.py:134` -- why traces are excluded.
- `demo-site/README.md` -- account, addresses, suggested goal.
- `docs/samples/` -- Phase 1 samples. Leave them, and link them from the index as Phase 1.

## Tasks & Acceptance

**Execution:**
- [ ] `backend/scripts/export_evidence.py` -- export and scan; a short self-test against a tiny fake session folder served by a stub, or a dry run against the `tptev` stack.
- [ ] Real runs: demo site, then automationexercise (fresh `tptev` stack, temp data).
- [ ] Export both, view every screenshot, write `docs/evidence/README.md`.
- [ ] Tear down the stack and delete the temp data.

**Acceptance Criteria:**
- Given the package, when a grader opens `docs/evidence/README.md`, then each brief item (approved test cases, generated code, run results with screenshots, a repair with evidence, model usage logs) points to at least one real file from each site where it applies.
- Given the package, when the scan runs again, then it finds no hits and no excluded file types.
- Given an approval in `approvals.json`, then its version and hash match the exported version file.

## Spec Change Log

## Verification

**Commands:**
- `cd backend && uv run ruff check scripts` -- expected: clean.
- `python3 backend/scripts/export_evidence.py --scan-only docs/evidence` -- expected: exit 0.

**Manual checks:**
- Open each screenshot. Open one `.py`, its plan version and its G1/G2/G3 records, and check that they agree.
