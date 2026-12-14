# Handoff: continue this project in a new Claude Code session

Written 2026-12-14, moving to another laptop. Treat what is under "How we work" as my instructions.

## The project

Human-in-the-Loop Web Testing Assistant, a course project (brief: `GenAI_Fall26_project.md`), built with the BMAD method (skills in `.claude/skills/bmad-*`). FastAPI backend, pydantic `contracts/`, a hardened Playwright Runner container, React/TS frontend, `docker compose`, and a local Ollama model (`qwen3:4b-instruct-2507-q4_K_M`). I have a deadline, so keep things moving.

Planning: `_bmad-output/planning-artifacts/` (`epics.md`, architecture spine, PRD). Progress: `_bmad-output/implementation-artifacts/` (`sprint-status.yaml`, one `spec-*.md` per story, `epic-N-context.md`, `deferred-work.md`).

## How we work

For each story:
1. Ground it in the real code first. If the story is vague, draft concrete decisions and Given/When/Then and get my approval before writing a spec.
2. Run `bmad-build`: step-01 (clarify/route), step-02 (plan), which writes `spec-X.md`, then Checkpoint 1 where I approve the spec before anything is implemented.
3. A subagent implements it with only the spec file as context. The prompt is exactly: "Read {spec_file} fully and implement it — the spec is the sole source of truth. Load every file listed in its frontmatter `context:` before you start. When done, report what you changed, how you verified it, and anything left incomplete or risky."
4. Verify independently: read the real diff, run the real tests yourself, try it in real containers, and fix what you find instead of only flagging it.
5. Mark the story done in `sprint-status.yaml` and the spec frontmatter.

Rules:
- No code-review stage after implementation.
- Never create git commits or push. I do every commit myself.
- Use subagents for the bmad-build workflow.
- No Swagger UI for manual testing; use curl or the real UI.
- For each epic: write all the remaining specs at once, ask me all the questions together, I approve, then build and test the stories one by one. (I asked for this in Epics 7 and 8; for 9 and 10 do the same.)
- Test each story yourself after it is built, then the whole epic. I do one manual test at the end of the epic: give me one step-by-step guide then, or run it in Claude in Chrome if I ask.
- Ask in plain words with examples and multiple-choice options, recommended one first. I don't like hard-to-understand questions.
- Say what is running and why when something takes long.

## Where we are

- Epics 1–7: done.
- **Epic 8** (repair tests after the page changes): 8.1 demo site and 8.2 rescan and compare are done and verified. **8.3, 8.4, 8.5, 8.6 have approved specs (status `ready-for-dev`); nothing of them is built.** Do not ask me to approve them again. Continue at step-03 (implement) with 8.3, then 8.4, 8.5, 8.6, then one full Epic 8 run and my manual test guide.
- Decisions I made (already written in the specs): a lost element stays in the code marked broken, the other tests run, and its test fails honestly (8.5); I can reject one proposed `changed` match (8.4); explanations are written automatically after a compare (8.3).
- Epics 9 and 10: stories are in `epics.md`, no specs yet.

Things to remember:
- 8.6: run `npm run gen:types` with the backend up. On Windows it adds a stray `"frontend": "file:../.."` line to `frontend/tools/typegen/package.json` and its lock file. Remove it, and check those two files before telling me to commit. The real fix is deferred to the end of Epic 10.
- Known limit from 8.2: with the current matching weights an element with few attributes can pass the 0.6 threshold on a weak name match (a "Help" link replaced by "Home" scores about 0.64 and is proposed as `changed`). G5 approval and 8.4's reject option are the safety net. Tell me if you want a stricter rule; don't change it silently.
- Other known limits: redirects to unapproved origins fail a test but are not blocked; login reuse copies cookies and local storage only; screenshots may show account details; the local model can ignore part of feedback.

## Setting up this laptop

- Needs: Docker Desktop, Ollama 0.40+, `uv`, git. Then `ollama pull qwen3:4b-instruct-2507-q4_K_M` and `docker compose up --build`. No `.env` is needed.
- Check the model runs on the GPU (`ollama ps` should show GPU). On the old laptop it ran on the CPU and a plan took 99 s.
- `[ollama] hardware` in `config.toml` and `docs/resources.md` name the old laptop's GPU. Update them for the machine the final measurements are taken on.
- `data/` is not in git, so this clone starts empty. My old sessions and plans are not here.

## Commands that work (Windows, Git Bash)

Backend tests fail natively on Windows (fsync PermissionError), so run them in Linux, from the repo root:

```sh
MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W):/repo:ro" -v tpt-uv-cache:/root/.cache/uv ghcr.io/astral-sh/uv:python3.12-bookworm-slim sh -c 'mkdir /w && cd /repo && tar -cf - --exclude=.venv --exclude=__pycache__ backend contracts config.toml demo-site | tar -xf - -C /w && cd /w/backend && uv sync -q && uv run pytest -q -p no:cacheprovider; uv run ruff check . ../contracts; cd ../contracts && uv run --project ../backend pytest -q -p no:cacheprovider'
```

Last results: backend 462 passed, 2 skipped; contracts 38 passed; ruff clean.

Runner tests run in the built runner image (`<project>-runner`, needs `--entrypoint sh` and the `httpx` version pinned in `runner/uv.lock`):

```sh
MSYS_NO_PATHCONV=1 docker run --rm --entrypoint sh -v "$(pwd -W):/repo:ro" test-tpt-main-runner -c 'pip install -q --target /tmp/dev httpx==<pinned> && cp -r /repo/runner /repo/demo-site /tmp/ && cd /tmp/runner && PYTHONPATH=/tmp/dev:/tmp/runner python -m pytest -q -p no:cacheprovider'
```

Last result: 78 passed. Frontend: `cd frontend && npm ci && npx vitest run && npm run lint && npx tsc -b` (last: 109 passed, clean).

Real-container checks: never test on my real `data/`. Copy it to a temp folder, mount the copy with an override file (`services: backend: volumes: ["<copy>:/app/data"]`), use a separate compose project name (`-p tptv`), and `down -v` and delete the copy afterwards.

Without commits, to see only one story's changes: `idx="$(pwd)/.git/snap-idx"; GIT_INDEX_FILE="$idx" git read-tree HEAD && GIT_INDEX_FILE="$idx" git add -A && GIT_INDEX_FILE="$idx" git write-tree; rm "$idx"` before and after, then `git diff <tree1> <tree2>`.

For the Epic 8 run: a working flow is to inspect `http://demo-site:8090/original/login.html` and `.../original/success.html` by address, scope all elements of both and add both as pages, set the goal from `demo-site/README.md`, create the plan (find it with `GET /api/v1/test_design/plans?session_id=`, not with the job id), edit and approve it, generate code, then inspect the two `/modified/` pages and call `POST /api/v1/maintenance/rescans`. Session changes need `If-Match: <rev>`. Expected: button and log-out `changed`, "Remember me" `ambiguous`, forgot-password link `missing`, username and password `unchanged`.
