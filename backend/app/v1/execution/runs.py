"""Test runs (Story 7.1): send one approved code version to the Runner and store what came back.

    runs/{run_id}/request.json      written once when the Runner accepted the run
    runs/{run_id}/screenshots/{tc_id}.png, traces/{tc_id}.zip
    runs/{run_id}/run.json          written once, after its blobs: a contracts RunResult

A run with a request.json and no run.json is in progress (or was, until a restart: recover()).
Whatever goes wrong after that, the run is stored, as failed with the reason and one entry per
test. The generated code is rendered and hashed here, never imported or executed.

A version runs once on G3; each later run also needs its own rerun approval, G4 (Story 7.4), and
may be limited to chosen tests.

A run may reuse the tester's manual login (Story 7.2). The backend only asks the Runner whether
there is one and records that it was reused; the login never reaches the backend.
"""

import asyncio
import contextlib
import hashlib
import logging
import time

from contracts import (
    DoneData,
    JobProgressEvent,
    JobQueuedEvent,
    ManifestCase,
    RunCase,
    RunManifest,
    RunResult,
    TestCodeContent,
    VersionEnvelope,
    is_id,
    new_id,
    utc_now,
)

from app.utils import gates, jobs, run_state, runner_client, store
from app.utils.code_render import case_lines, render_code
from app.utils.config import get_config
from app.utils.errors import ApiError
from app.v1.execution.schemas import RunStarted

log = logging.getLogger("app.execution")

POLL_INTERVAL_S = 0.2
STATE_CHECK_S = 3.0  # how often the Runner is asked whether it still has the run
RELAY_DRAIN_S = 1.0
TEST_OVERHEAD_MS = 60_000  # per test, on top of its limit: starting a browser and saving the evidence
BLOBS = {"screenshot": ("screenshots", "png"), "trace": ("traces", "zip")}


def run_dir(run_id: str) -> str:
    return f"runs/{run_id}"


def load_request(run_id: str) -> dict | None:
    path = f"{run_dir(run_id)}/request.json"
    return store.read_json(path) if store.exists(path) else None


def load_result(run_id: str) -> RunResult | None:
    path = f"{run_dir(run_id)}/run.json"
    return RunResult.model_validate(store.read_json(path)) if store.exists(path) else None


def run_ids(code_id: str, version: int) -> list[str]:
    """The runs of one code version, oldest first."""
    found = []
    for run_id in store.list_dir("runs"):
        if is_id(run_id, "run"):
            request = load_request(run_id)
            if request and (request["code_id"], request["version"]) == (code_id, version):
                found.append(run_id)
    return found


# ---------------------------------------------------------------- start


def _manifest(
    run_id: str, envelope: VersionEnvelope, content: TestCodeContent, tc_ids: set[str], reuse_login: bool
) -> tuple[RunManifest, dict[str, str]]:
    config = get_config()
    files = render_code(content)
    test_file = next(path for path in files if path.startswith("tests/"))
    lines = case_lines(content)
    cases = [c for c in content.cases if c.tc_id in tc_ids]  # in the code's order
    test_timeout_ms = config.execution.test_timeout_ms
    manifest = RunManifest(
        run_id=run_id,
        session_id=envelope.session_id,
        code_id=envelope.id,
        version=envelope.version,
        content_sha256=envelope.content_sha256,
        files={path: hashlib.sha256(text.encode("utf-8")).hexdigest() for path, text in files.items()},
        allowed_origins=gates.approved_origins(envelope.session_id),
        test_timeout_ms=test_timeout_ms,
        run_timeout_ms=config.runner.job_timeout_ms + len(cases) * (test_timeout_ms + TEST_OVERHEAD_MS),
        cases=[
            ManifestCase(tc_id=c.tc_id, test_name=c.test_name, file=test_file, lines=lines[c.test_name]) for c in cases
        ],
        reuse_login=reuse_login,
        login_origins=gates.code_origins(content) if reuse_login else [],
    )
    return manifest, files


def _chosen(content: TestCodeContent, tc_ids: list[str] | None, first_run: bool) -> set[str]:
    """The tests to run (all when `tc_ids` is None); 422 for a choice that can't be run."""
    every = {c.tc_id for c in content.cases}
    if tc_ids is None:
        return every
    chosen = set(tc_ids)
    if not chosen:
        raise ApiError(422, "invalid_tc_ids", "choose at least one test, or leave tc_ids out to run all")
    if unknown := sorted(chosen - every):
        raise ApiError(422, "invalid_tc_ids", "the code has no such test", {"unknown": unknown})
    if first_run and chosen != every:
        raise ApiError(422, "invalid_tc_ids", "the first run of a version is always all of its tests")
    return chosen


async def start(envelope: VersionEnvelope, reuse_login: bool = False, tc_ids: list[str] | None = None) -> RunStarted:
    """Queue one run of a code version. GateError (403) without the approvals, 422 for a bad choice
    of tests, 409 while another run is active or when there is no login to reuse, 503 when the
    Runner can't take it. A refused run stores nothing, so it uses up no approval."""
    session_id = envelope.session_id
    run_state.require_idle()
    run_count = len(run_ids(envelope.id, envelope.version))
    if run_count:
        gates.require("execution.rerun", session_id, envelope.id, envelope.version, run_count)
    gates.require("execution.run", session_id, envelope.id, envelope.version)
    content = TestCodeContent.model_validate(envelope.content)
    chosen = _chosen(content, tc_ids, first_run=not run_count)
    run_id = new_id("run")
    run_state.reserve(run_id)  # nothing was awaited since the checks above
    try:
        manifest, files = _manifest(run_id, envelope, content, chosen, reuse_login)
        if reuse_login and not await runner_client.has_login(session_id, manifest.login_origins):
            raise ApiError(409, "no_login", "sign in by hand in the browser first")
        accepted = await runner_client.run_tests(manifest, files)
        request = {
            "run_id": run_id,
            "session_id": session_id,
            "code_id": envelope.id,
            "version": envelope.version,
            "content_sha256": envelope.content_sha256,
            "cases": [{"tc_id": c.tc_id, "test_name": c.test_name} for c in manifest.cases],
            "run_timeout_ms": manifest.run_timeout_ms,
            "started_at": utc_now().isoformat(),
            "login_reused": reuse_login,
        }
        store.write_once(f"{run_dir(run_id)}/request.json", request)
    except runner_client.RunnerError as exc:
        run_state.release(run_id)
        log.warning("runner unavailable", extra={"session_id": session_id, "job_id": run_id})
        raise ApiError(503, "runner_unavailable", f"the Runner could not take the run ({exc.message})") from exc
    except BaseException:
        run_state.release(run_id)
        raise
    log.info("run accepted", extra={"session_id": session_id, "job_id": run_id})
    _follow(request)
    return RunStarted(run_id=run_id, job_id=run_id, queue_position=accepted.queue_position)


# ---------------------------------------------------------------- watch and store


def _failed(request: dict, reason: str) -> RunResult:
    """The record of a run that produced no usable result: every test is listed, none has evidence."""
    return RunResult(
        run_id=request["run_id"],
        code_id=request["code_id"],
        version=request["version"],
        content_sha256=request["content_sha256"],
        status="failed",
        reason=reason,
        cases=[
            RunCase(
                **case,
                status="error",
                duration_ms=0,
                message=reason,
                note="No result, screenshot or trace came back for this test.",
            )
            for case in request["cases"]
        ],
        browser_ms=0,
        started_at=request["started_at"],
        login_reused=request.get("login_reused", False),
    )


def _copy_blob(run_id: str, tc_id: str, source: str | None, kind: str) -> str | None:
    """Copy one Runner file into runs/{run_id}/; its path relative to data/, or None if missing."""
    data = runner_client.read_blob(run_id, source) if source else None
    if data is None:
        return None
    folder, suffix = BLOBS[kind]
    dest = f"{run_dir(run_id)}/{folder}/{tc_id}.{suffix}"
    with contextlib.suppress(store.AlreadyExistsError):  # an earlier, interrupted import copied it
        store.write_once(dest, data)
    return dest


def _imported(request: dict) -> RunResult:
    """The Runner's result with its blobs copied into data/. Raises when it is not this run's result."""
    run_id = request["run_id"]
    result = runner_client.read_run_result(run_id)
    for name in ("run_id", "code_id", "version", "content_sha256"):
        if getattr(result, name) != request[name]:
            raise ValueError(f"result.json has another {name}")
    if result.reason and not result.cases:  # the Runner refused the job: list every test
        refused = _failed(request, result.reason)
        refused.browser_ms = result.browser_ms
        return refused
    if [(c.tc_id, c.test_name) for c in result.cases] != [(c["tc_id"], c["test_name"]) for c in request["cases"]]:
        raise ValueError("result.json does not list exactly the run's tests")
    for case in result.cases:
        case.screenshot = _copy_blob(run_id, case.tc_id, case.screenshot, "screenshot")
        case.trace = _copy_blob(run_id, case.tc_id, case.trace, "trace")
    if result.reason or any(c.status != "passed" for c in result.cases):
        result.status = "failed"
    result.login_reused = request.get("login_reused", False)
    return result


def _finish(request: dict, reason: str | None = None) -> None:
    """Store the run once: the Runner's result, or a failed record with `reason` (or with why the
    result could not be used). Then clean up and free the Runner."""
    run_id = request["run_id"]
    extra = {"session_id": request["session_id"], "job_id": run_id}
    try:
        if load_result(run_id) is None:
            if reason is None:
                try:
                    result = _imported(request)
                except Exception as exc:  # noqa: BLE001 - stored as a failed run, never lost
                    log.error("run result could not be imported", exc_info=exc, extra=extra)
                    result = _failed(request, f"The Runner result could not be used ({type(exc).__name__}).")
            else:
                result = _failed(request, reason)
            store.write_once(f"{run_dir(run_id)}/run.json", result)
            log.info("run stored", extra=extra)
        runner_client.cleanup(run_id)
    finally:
        run_state.release(run_id)


async def _relay(job: jobs.Job) -> None:
    """Pass on the Runner's queued and progress events."""
    try:
        async with contextlib.aclosing(runner_client.stream_events(job.job_id)) as events:
            async for event in events:
                if not isinstance(event, JobQueuedEvent | JobProgressEvent):
                    return
                job.emit(event)
    except runner_client.RunnerError:
        log.info("runner event stream unavailable", extra={"job_id": job.job_id})


async def _wait(run_id: str, run_timeout_ms: int) -> str | None:
    """Until DONE (None), or the reason the run will never have it."""
    # the run's own limit, after whatever was already queued in front of it
    limit_ms = run_timeout_ms + get_config().runner.job_timeout_ms
    deadline = time.monotonic() + limit_ms / 1000
    next_check = time.monotonic() + STATE_CHECK_S
    gone = 0
    while not runner_client.result_ready(run_id):
        now = time.monotonic()
        if now > deadline:
            return f"The Runner did not finish the run within {limit_ms} ms."
        if now >= next_check:
            next_check = now + STATE_CHECK_S
            gone = gone + 1 if await runner_client.run_active(run_id) is False else 0
            if gone >= 2 and not runner_client.result_ready(run_id):
                return "The Runner stopped or restarted while running the tests."
        await asyncio.sleep(POLL_INTERVAL_S)
    return None


def _follow(request: dict) -> None:
    run_id = request["run_id"]

    async def runner(job: jobs.Job) -> DoneData:
        relay = asyncio.create_task(_relay(job))
        try:
            try:
                reason = await _wait(run_id, request["run_timeout_ms"])
                if reason is None:
                    await asyncio.wait({relay}, timeout=RELAY_DRAIN_S)
            except Exception as exc:  # noqa: BLE001 - stored as a failed run
                log.error("watching the run failed", exc_info=exc, extra={"job_id": run_id})
                reason = f"The backend failed while waiting for the run ({type(exc).__name__})."
            _finish(request, reason)
        finally:
            relay.cancel()
        return DoneData(result_kind="run", result_id=run_id)

    jobs.start(run_id, request["session_id"], runner)


# ---------------------------------------------------------------- restart


async def recover() -> None:
    """At startup: store every run a restart left without a run.json. A run whose result is there
    is imported; one the Runner is still doing is followed again; any other one failed."""
    for run_id in store.list_dir("runs"):
        if not is_id(run_id, "run"):
            continue
        try:
            request = load_request(run_id)
            if request is None or load_result(run_id) is not None:
                continue
            active = None if runner_client.result_ready(run_id) else await runner_client.run_active(run_id)
            if runner_client.result_ready(run_id):
                _finish(request)
            elif active and run_state.active() is None:
                run_state.reserve(run_id)
                _follow(request)
            else:
                _finish(request, "The run was interrupted by a restart before its result arrived.")
        except Exception as exc:  # noqa: BLE001 - one bad folder must not block startup
            log.error("could not recover a run", exc_info=exc, extra={"job_id": run_id})
