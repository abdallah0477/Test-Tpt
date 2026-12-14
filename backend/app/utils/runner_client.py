"""The only code that talks to the Runner (AD-2, AD-19).

HTTP (base URL = config runner.url):
    health()                           GET  /health      -> bool
    inspect(session_id, job_id, url)   POST /inspect     -> JobAccepted
    reinspect(session_id, job_id, url) POST /reinspect   -> JobAccepted
    inspect_current(session_id, job_id) POST /inspect_current -> JobAccepted (no load: the newest tab as it is)
    blocked_origins(session_id)        GET  /blocked     -> list of origins page navigations were blocked for
    allow_origins(session_id)          POST /allow_origins (the G0 origins, into the open context)
    verify_locators(session_id, job_id, url, locators)
                                       POST /verify_locators -> JobAccepted
    verify_current(session_id, job_id, locators)
                                       POST /verify_locators, current_page (no load: the newest tab as it is)
    has_login(session_id, origins)     POST /has_login -> bool; nothing of the login comes back
    run_tests(manifest, files)         tests/{run_id}/ on the exchange volume, then POST /run_tests
    run_active(run_id)                 GET  /runs/{run_id} -> bool, or None if the Runner can't say
    close(session_id)                  POST /close
    stream_events(job_id)              GET  /events?job_id=  -> async iterator of contracts SseEvent

Every load first calls gates.require("runner.load_url", ...) and sends
gates.approved_origins(session) as the allow-list (AD-15).

Exchange volume (config runner.exchange_dir), written by the Runner:
    out/{job_id}/result.json, screenshot.png, crops/{finding_id}.png, DONE (last)
A locator check (vfy_) writes only result.json and DONE.
A test run (run_) writes result.json, cases/{tc_id}.png and .zip, and DONE. Its input,
tests/{run_id}/ (rendered files and manifest.json), is written here once and never changed.
Read with result_ready(), read_result() / read_check_result() / read_run_result(), read_blob();
remove with cleanup().
"""

import hashlib
import logging
import shutil
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
from contracts import (
    AllowOriginsRequest,
    BlockedOrigins,
    InspectionResult,
    InspectRequest,
    JobAccepted,
    LocatorCheckResult,
    LocatorToCheck,
    LoginCheck,
    LoginCheckRequest,
    RunJobState,
    RunManifest,
    RunResult,
    RunTestsRequest,
    SseEvent,
    VerifyLocatorsRequest,
    is_id,
    parse_event,
)
from pydantic import ValidationError

from app.utils import gates
from app.utils.config import get_config

log = logging.getLogger("app.runner_client")

# Tests replace this with an httpx.MockTransport (a fake Runner).
transport: httpx.AsyncBaseTransport | None = None

REQUEST_TIMEOUT_S = 10.0
LOGIN_CHECK_TIMEOUT_S = 60.0  # the question waits behind whatever the Runner is doing
DONE_MARKER = "DONE"
RESULT_FILE = "result.json"


class RunnerError(Exception):
    """The Runner refused or failed a request."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class RunnerUnavailableError(RunnerError):
    """The Runner could not be reached at all (connection refused, DNS, timeout)."""


def _client(timeout: httpx.Timeout | float = REQUEST_TIMEOUT_S) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=get_config().runner.url, transport=transport, timeout=timeout)


async def _post(path: str, body: dict, timeout: float = REQUEST_TIMEOUT_S) -> httpx.Response:
    try:
        async with _client(timeout) as client:
            response = await client.post(path, json=body)
    except httpx.TransportError as exc:
        raise RunnerUnavailableError(f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__) from exc
    if response.status_code >= 400:
        raise RunnerError(f"Runner answered {path} with HTTP {response.status_code}", response.status_code)
    return response


async def health() -> bool:
    try:
        async with _client(timeout=3.0) as client:
            response = await client.get("/health")
    except httpx.TransportError:
        return False
    return response.status_code == 200


async def _load(path: str, session_id: str, job_id: str, url: str) -> JobAccepted:
    gates.require("runner.load_url", session_id, url)
    request = InspectRequest(
        job_id=job_id,
        session_id=session_id,
        url=url,
        allowed_origins=gates.approved_origins(session_id),
        load_timeout_ms=get_config().inspection.load_timeout_ms,
    )
    response = await _post(path, request.model_dump(mode="json"))
    return _accepted(path, response)


def _accepted(path: str, response: httpx.Response) -> JobAccepted:
    try:
        return JobAccepted.model_validate(response.json())
    except (ValueError, ValidationError) as exc:
        raise RunnerError(f"Runner answered {path} with an invalid body") from exc


async def inspect(session_id: str, job_id: str, url: str) -> JobAccepted:
    return await _load("/inspect", session_id, job_id, url)


async def reinspect(session_id: str, job_id: str, url: str) -> JobAccepted:
    """Re-inspect in the Session's long-lived inspection context (manual login, AD-20)."""
    return await _load("/reinspect", session_id, job_id, url)


async def inspect_current(session_id: str, job_id: str) -> JobAccepted:
    """Inspect the Session browser's newest tab without loading anything; the backend checks the
    reported address against G0 before storing the result (Story 6.7)."""
    request = InspectRequest(
        job_id=job_id,
        session_id=session_id,
        allowed_origins=gates.approved_origins(session_id),
        load_timeout_ms=get_config().inspection.load_timeout_ms,
        current_page=True,
    )
    response = await _post("/inspect_current", request.model_dump(mode="json"))
    return _accepted("/inspect_current", response)


async def blocked_origins(session_id: str) -> list[str]:
    try:
        async with _client() as client:
            response = await client.get("/blocked", params={"session_id": session_id})
    except httpx.TransportError as exc:
        raise RunnerUnavailableError(str(exc) or type(exc).__name__) from exc
    if response.status_code >= 400:
        raise RunnerError(f"Runner answered /blocked with HTTP {response.status_code}", response.status_code)
    try:
        return BlockedOrigins.model_validate(response.json()).origins
    except (ValueError, ValidationError) as exc:
        raise RunnerError("Runner answered /blocked with an invalid body") from exc


async def allow_origins(session_id: str) -> None:
    request = AllowOriginsRequest(session_id=session_id, allowed_origins=gates.approved_origins(session_id))
    await _post("/allow_origins", request.model_dump(mode="json"))


async def verify_locators(session_id: str, job_id: str, url: str, locators: list[LocatorToCheck]) -> JobAccepted:
    """Count each locator on the live page, in the Session's inspection context (Story 6.4)."""
    gates.require("runner.load_url", session_id, url)
    request = VerifyLocatorsRequest(
        job_id=job_id,
        session_id=session_id,
        url=url,
        allowed_origins=gates.approved_origins(session_id),
        locators=locators,
        load_timeout_ms=get_config().inspection.load_timeout_ms,
    )
    response = await _post("/verify_locators", request.model_dump(mode="json"))
    return _accepted("/verify_locators", response)


async def verify_current(session_id: str, job_id: str, locators: list[LocatorToCheck]) -> JobAccepted:
    """Count each locator on the newest tab without loading anything; the backend checks the reported
    address before recording the counts (Story 6.8)."""
    request = VerifyLocatorsRequest(
        job_id=job_id,
        session_id=session_id,
        allowed_origins=gates.approved_origins(session_id),
        locators=locators,
        load_timeout_ms=get_config().inspection.load_timeout_ms,
        current_page=True,
    )
    response = await _post("/verify_locators", request.model_dump(mode="json"))
    return _accepted("/verify_locators", response)


async def has_login(session_id: str, origins: list[str]) -> bool:
    """Whether the Session's inspection context holds a cookie or local storage for these origins
    (Story 7.2)."""
    request = LoginCheckRequest(session_id=session_id, origins=origins)
    response = await _post("/has_login", request.model_dump(mode="json"), LOGIN_CHECK_TIMEOUT_S)
    try:
        return LoginCheck.model_validate(response.json()).available
    except (ValueError, ValidationError) as exc:
        raise RunnerError("Runner answered /has_login with an invalid body") from exc


def _write_job_files(run_id: str, files: dict[str, bytes]) -> None:
    """tests/{run_id}/, each file created once (`x` mode: an existing one is never overwritten)."""
    root = get_config().runner.exchange_dir / "tests" / run_id
    root.mkdir(parents=True)
    for path, data in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as f:
            f.write(data)


async def run_tests(manifest: RunManifest, files: dict[str, str]) -> JobAccepted:
    """Write the run's files and manifest and queue it. Gated (execution.run); `files` must be the
    rendered files whose hashes the manifest holds."""
    if not is_id(manifest.run_id, "run"):
        raise ValueError(f"not a run id: {manifest.run_id!r}")
    gates.require("execution.run", manifest.session_id, manifest.code_id, manifest.version)
    payload = manifest.model_dump_json(indent=2).encode("utf-8")
    contents = {path: text.encode("utf-8") for path, text in files.items()}
    if {path: hashlib.sha256(data).hexdigest() for path, data in contents.items()} != manifest.files:
        raise ValueError("the manifest does not describe these files")
    request = RunTestsRequest(
        job_id=manifest.run_id,
        session_id=manifest.session_id,
        code_id=manifest.code_id,
        version=manifest.version,
        content_sha256=manifest.content_sha256,
        manifest_sha256=hashlib.sha256(payload).hexdigest(),
        test_timeout_ms=manifest.test_timeout_ms,
        run_timeout_ms=manifest.run_timeout_ms,
        reuse_login=manifest.reuse_login,
    )
    try:
        _write_job_files(manifest.run_id, {**contents, "manifest.json": payload})
    except OSError as exc:
        raise RunnerError(f"the exchange volume could not be written ({type(exc).__name__})") from exc
    response = await _post("/run_tests", request.model_dump(mode="json"))
    return _accepted("/run_tests", response)


async def run_active(run_id: str) -> bool | None:
    """Whether the Runner still has the run; None when it can't be asked or gives no usable answer."""
    try:
        async with _client(timeout=3.0) as client:
            response = await client.get(f"/runs/{run_id}")
        if response.status_code != 200:
            return None
        return RunJobState.model_validate(response.json()).active
    except (httpx.TransportError, ValueError, ValidationError):
        return None


async def close(session_id: str) -> None:
    await _post("/close", {"session_id": session_id})


async def stream_events(job_id: str) -> AsyncIterator[SseEvent]:
    """Typed events of one job from the Runner's SSE stream. Ends when the stream closes.

    Raises RunnerUnavailableError if the stream can't be opened.
    """
    timeout = httpx.Timeout(REQUEST_TIMEOUT_S, read=None)
    try:
        async with _client(timeout=timeout) as client:
            async with client.stream("GET", "/events", params={"job_id": job_id}) as response:
                if response.status_code >= 400:
                    raise RunnerError(f"Runner answered /events with HTTP {response.status_code}")
                data: list[str] = []
                async for line in response.aiter_lines():
                    if line.startswith("data:"):
                        data.append(line[5:].removeprefix(" "))
                    elif not line.strip() and data:
                        event = _parse("\n".join(data))
                        data = []
                        if event is not None and event.job_id == job_id:
                            yield event
    except httpx.TransportError as exc:
        raise RunnerUnavailableError(str(exc) or type(exc).__name__) from exc


def _parse(raw: str) -> SseEvent | None:
    try:
        return parse_event(raw)
    except ValidationError:
        log.warning("ignored an invalid Runner event")
        return None


# ---------------------------------------------------------------- exchange volume


def _job_dir(job_id: str) -> Path:
    if not (is_id(job_id, "ins") or is_id(job_id, "run") or is_id(job_id, "vfy")):
        raise ValueError(f"not a job id: {job_id!r}")
    return get_config().runner.exchange_dir / "out" / job_id


def result_ready(job_id: str) -> bool:
    return (_job_dir(job_id) / DONE_MARKER).is_file()


def finished_jobs() -> list[str]:
    """Job ids in out/ whose DONE marker is present."""
    out = get_config().runner.exchange_dir / "out"
    if not out.is_dir():
        return []
    return sorted(p.name for p in out.iterdir() if is_id(p.name, "ins") and (p / DONE_MARKER).is_file())


def read_result(job_id: str) -> InspectionResult:
    """Parse out/{job_id}/result.json. Raises ValueError/ValidationError/OSError if it's missing or invalid."""
    return InspectionResult.model_validate_json((_job_dir(job_id) / RESULT_FILE).read_bytes())


def read_check_result(job_id: str) -> LocatorCheckResult:
    """result.json of a locator check; raises like read_result()."""
    return LocatorCheckResult.model_validate_json((_job_dir(job_id) / RESULT_FILE).read_bytes())


def read_run_result(job_id: str) -> RunResult:
    """result.json of a test run; raises like read_result()."""
    return RunResult.model_validate_json((_job_dir(job_id) / RESULT_FILE).read_bytes())


def read_blob(job_id: str, relative: str) -> bytes | None:
    """A file the result points to (path relative to out/{job_id}/); None if missing or outside the job folder."""
    base = _job_dir(job_id).resolve()
    full = (base / relative).resolve()
    if base not in full.parents or not full.is_file():
        return None
    return full.read_bytes()


def cleanup(job_id: str) -> None:
    shutil.rmtree(_job_dir(job_id), ignore_errors=True)
