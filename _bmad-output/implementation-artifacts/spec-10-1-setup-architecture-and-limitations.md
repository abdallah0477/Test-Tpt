---
title: 'Setup, architecture and limitations'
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

**Problem:** `README.md`, `docs/design-document.md` and `docs/resources.md` still describe Phase 1 on the old RTX 3060 laptop. A grader can't set up or understand the Phase 2 system from them, and `gen:types` can still edit its own package files on Windows.

**Approach:** Rewrite the three documents to describe the system as built, measured on the Apple M5. Prove the README on a clean copy, including the demo site. Make `gen:types` unable to change its package files.

## Boundaries & Constraints

**Always:**
- README: Phase 2 title. macOS/Windows/Linux setup kept. A new "Full workflow" section walks the panels in order (inspect → goal and Scope → Test plan → Code → Runs → Maintenance → History → Usage), with one line per gate (G0–G5) and the demo-site addresses. Troubleshooting uses M5 numbers and says four services. The Development section gives native test commands for macOS/Linux, the Docker command for Windows backend tests, and `gen:types`. It links to the evidence (10.2) and the demo script (10.3).
- Design document as built: components including demo-site and `versions`; a Phase 2 data-flow diagram (plan → G1 → render → static and live validation → G2 → G3 → run → feedback → revision → G1…, G4 rerun; rescan → compare → explanations → clarification → G5 → validation → G3); gates and validation tables as enforced (`gates.require`); data layout; model configuration and hardware (M5). New sections:
  - "Changes since Phase 1 and why", covering template-only codegen, multi-page tests, login reuse, feedback revisions, automatic repair explanations, demo site, restore, averages, and the Week 9 feedback (it asked for no changes, see the decisions below).
  - "Where each part lives": a table mapping each feature to its backend folder, frontend folder and Runner part.
  - "How to read a generated test": one page object per page, one test per case, member names, rendered `.py` vs `content`, with an excerpt from 10.1's own demo-site run.
  - "Known limitations": refreshed from the context list, with the stale items removed.
- resources.md: rerun `scripts/benchmark.py` on the M5 and delete the "still Phase 1" note. Add a Phase 2 table for `test_design` and `maintenance` calls: count, mean/p95 response, prompt and completion tokens, tokens/s, failed-then-retried count. Add a "Rate limits and resource limits" section: one model loaded, calls serialized (`OLLAMA_NUM_PARALLEL=1`, `wait_ms`), `request_timeout_ms` 300 s, Runner job 120 s, test 60 s, prompt budget 8192 − 1536, cloud RPM/TPM when enabled. Explain "reused vs fresh" (`reused: true`, excluded from averages).
- Every figure comes from a real measurement on the M5, with its date.
- Clean-clone check: copy the repo to a temp folder without `data/`, `node_modules`, `.venv`, then follow the README word for word with `-p tptclean` and run the demo-site flow end to end. Fix the README wherever it was wrong, then `down -v` and delete the copy.

**Ask First:** any change under `backend/app`, `runner/`, `frontend/src`, `contracts/`.

**Never:** test on the real `data/`; invent or carry over RTX figures as M5 figures; edit generated types by hand.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Clean clone, macOS | README only | all four services healthy, demo-site flow completes | README fixed where it was wrong |
| Benchmark on M5 | no `nvidia-smi` | table filled; memory column from `ollama ps` size, labelled | never a fake VRAM number |
| `gen:types`, lock in sync | backend up | `schema.d.ts` written, typegen `package.json`/lock checksums unchanged | N/A |
| `gen:types`, lock out of sync | edited package.json | command fails loudly | no silent rewrite |

**Decision (planner, why here):** the `gen:types` fix is a task in this story rather than its own spec. It is one script line, it belongs to "reproducible setup", and the README's Development section has to describe it anyway. The change: `"gen:types": "npm ci --prefix tools/typegen --no-audit --no-fund --silent && node tools/typegen/gen.mjs"`. `npm ci` never writes `package.json` or the lock file and fails if they disagree, so the stray `file:../..` entry can't appear whatever its cause.

**Decided by the tester:** the Week 9 feedback asked for no changes. The design document says so plainly, then lists the architecture changes we made on our own since Phase 1 and why.

**Decided (technical defaults, tester approved the specs):** Phase 2 model-call times and tokens come from the real usage log of the demo-site flow run for this story, summarised by `backend/scripts/usage_table.py`; `benchmark.py` is not extended to draft plans or explain repairs. The `gen:types` fix is verified on macOS (the two typegen files stay byte-identical); a Windows check is optional, noted in the README, not required to finish.

</frozen-after-approval>

## Code Map

- `README.md` -- setup, Full workflow, troubleshooting, Development, links.
- `docs/design-document.md` -- sections listed above; mermaid kept.
- `docs/resources.md` -- benchmark block (script-owned markers), new Phase 2 table and limits section.
- `backend/scripts/benchmark.py` -- when `nvidia-smi` is missing, use the model's loaded size from Ollama `/api/ps` and rename that column and footnote to "model memory". Not app code.
- `backend/scripts/usage_table.py` (new, stdlib only) -- reads a `model_calls.jsonl` and its `responses/` folder, groups by feature and mode, and writes the Phase 2 table between `<!-- phase2-usage:start/end -->` in `resources.md`.
- `frontend/package.json` -- the `gen:types` line (the only app-tree change).
- `frontend/tools/typegen/package.json`, `package-lock.json` -- must stay byte-identical.

## Tasks & Acceptance

**Execution:**
- [ ] `frontend/package.json` -- `gen:types` uses `npm ci`; run it with the backend up and compare checksums.
- [ ] `backend/scripts/benchmark.py`, new `usage_table.py` -- M5 memory fallback; Phase 2 table writer.
- [ ] Run the benchmark and a full demo-site flow on the M5 (fresh data folder, `-p tptclean`), then feed that flow's usage log to `usage_table.py`.
- [ ] `README.md`, `docs/design-document.md`, `docs/resources.md` -- rewrite as above.
- [ ] Remove the `gen:types` entry from `deferred-work.md`.

**Acceptance Criteria:**
- Given a clean copy on macOS, when the README is followed literally, then the whole Phase 2 workflow runs on the demo site with no step taken from outside the README.
- Given the three documents, when they are searched for "RTX", "Phase 1 benchmark" or "not handled yet", then the only hits are in the "Changes since Phase 1" section.

## Spec Change Log

## Verification

**Commands:**
- `cd frontend && shasum tools/typegen/package*.json && npm run gen:types && shasum tools/typegen/package*.json && npx tsc -b` -- expected: identical checksums, tsc exit 0.
- `cd backend && uv run ruff check scripts` -- expected: clean.

**Manual checks:**
- Clean-clone run as above. Every link in the README resolves once 10.2 and 10.3 are done (recheck at the end of the epic).
