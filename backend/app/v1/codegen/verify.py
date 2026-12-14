"""Live locator verification of a stored test_code version (Story 6.4).

The Runner loads the source Inspection's page in the Session's inspection context and counts
each member's locator. Each verification appends one record of kind `live` to validation.jsonl;
it passes only if the page loaded fully and every count is exactly 1. Every failure (missing G0,
unreachable page, timeout, Runner trouble) appends a failed record with the reason. Checks with
no element target have no member, so there is nothing to count for them (AD-13).

The generated code is never run, and nothing on the page is acted on.
"""

import asyncio
import contextlib
import logging
import time
from urllib.parse import urlsplit, urlunsplit

from contracts import (
    DoneData,
    Inspection,
    JobProgressEvent,
    JobQueuedEvent,
    LocatorCheckResult,
    LocatorToCheck,
    MemberCount,
    TestCodeContent,
    ValidationProblem,
    ValidationRecord,
    VersionEnvelope,
    new_id,
)

from app.utils import gates, jobs, runner_client, store
from app.utils.code_render import render_code
from app.utils.config import get_config
from app.v1.codegen import validate

log = logging.getLogger("app.codegen")

POLL_INTERVAL_S = 0.2
RELAY_DRAIN_S = 1.0  # after DONE, how long to wait for the Runner's last progress events


def _append(
    code_id: str,
    envelope: VersionEnvelope,
    problems: list[ValidationProblem],
    *,
    counts: list[MemberCount] | None = None,
    final_url: str | None = None,
    browser_ms: int | None = None,
) -> ValidationRecord:
    record = ValidationRecord(
        code_id=code_id,
        version=envelope.version,
        content_sha256=envelope.content_sha256,
        kind="live",
        passed=not problems,
        problems=problems,
        counts=counts,
        final_url=final_url,
        browser_ms=browser_ms,
    )
    store.append_jsonl(validate.validation_path(code_id), record.model_dump(mode="json"))
    return record


def _failure(rule: str, message: str) -> list[ValidationProblem]:
    return [ValidationProblem(rule=rule, message=message)]


def _same_url(a: str, b: str) -> bool:
    """Equal as the browser would report them (scheme/host case, empty path as `/`)."""

    def normal(url: str) -> str:
        parts = urlsplit(url)
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", parts.query, parts.fragment))

    return normal(a) == normal(b)


def _count_problems(content: TestCodeContent, url: str, result: LocatorCheckResult) -> list[ValidationProblem]:
    """One `locator_live` problem per member that does not match exactly one element."""
    found = {c.member: c.match_count for c in result.counts}
    redirect = ""
    if result.final_url and not _same_url(result.final_url, url):
        redirect = (
            f" The page redirected to {result.final_url}: if it needs a login, sign in by hand in the "
            "visible browser and verify again."
        )
    files = render_code(content)
    problems = []
    for po in content.page_objects:
        path = f"pages/{po.module}.py"
        for m in po.members:
            count = found[m.name]
            if count == 1:
                continue
            problems.append(
                ValidationProblem(
                    file=path,
                    line=validate.member_line(files.get(path, ""), m.name),
                    rule="locator_live",
                    message=f"{m.name} matched {count} elements on the live page, not exactly 1.{redirect}",
                    member=m.name,
                )
            )
    return problems


def _members(content: TestCodeContent) -> list[LocatorToCheck]:
    return [
        LocatorToCheck(member=m.name, strategy=m.strategy, args=m.args)
        for po in content.page_objects
        for m in po.members
    ]


async def _relay(job: jobs.Job) -> None:
    """Pass on the Runner's queued and progress events; its own done/failed only ends the relay."""
    try:
        async with contextlib.aclosing(runner_client.stream_events(job.job_id)) as events:
            async for event in events:
                if not isinstance(event, JobQueuedEvent | JobProgressEvent):
                    return
                job.emit(event)
    except runner_client.RunnerError:
        log.info("runner event stream unavailable", extra={"job_id": job.job_id})


async def _check(
    job: jobs.Job, code_id: str, envelope: VersionEnvelope, content: TestCodeContent, url: str
) -> ValidationRecord:
    """Send the job, wait for DONE, and append the record of what came back."""
    extra = {"session_id": job.session_id, "job_id": job.job_id}
    members = _members(content)
    job.progress("send", f"Sending {len(members)} locator(s) to the Runner", None, None)
    try:
        await runner_client.verify_locators(job.session_id, job.job_id, url, members)
    except gates.GateError as exc:
        return _append(code_id, envelope, _failure("gate", exc.message))
    except runner_client.RunnerError as exc:
        log.warning("runner unavailable", extra=extra)
        message = f"The Runner service could not start the locator check ({exc.message})."
        return _append(code_id, envelope, _failure("runner_error", message))

    timeout_ms = get_config().runner.job_timeout_ms
    deadline = time.monotonic() + timeout_ms / 1000
    relay = asyncio.create_task(_relay(job))
    try:
        while not runner_client.result_ready(job.job_id):
            if time.monotonic() > deadline:
                log.warning("runner job timed out", extra=extra)
                message = (
                    f"The Runner did not finish within {timeout_ms} ms. Possible causes: a very slow page, "
                    "a long Runner queue, or the Runner stopped."
                )
                return _append(code_id, envelope, _failure("timeout", message))
            await asyncio.sleep(POLL_INTERVAL_S)
        await asyncio.wait({relay}, timeout=RELAY_DRAIN_S)
    finally:
        relay.cancel()

    result = runner_client.read_check_result(job.job_id)
    if (result.job_id, result.session_id) != (job.job_id, job.session_id):
        raise ValueError("result.json belongs to another job")
    if result.status == "ok":
        if sorted(c.member for c in result.counts) != sorted(m.member for m in members):
            raise ValueError("result.json does not count every member exactly once")
        problems = _count_problems(content, url, result)
    else:
        problems = _failure(result.status, result.reason or f"The locator check ended with {result.status}.")
    return _append(
        code_id,
        envelope,
        problems,
        counts=result.counts,
        final_url=result.final_url,
        browser_ms=result.browser_ms,
    )


def start(code_id: str, envelope: VersionEnvelope, inspection: Inspection) -> jobs.Job:
    """Start the background verification of one version. Without G0: record it, then raise GateError."""
    content = TestCodeContent.model_validate(envelope.content)
    url = inspection.final_url or inspection.requested_url
    session_id = envelope.session_id
    try:
        gates.require("runner.load_url", session_id, url)
    except gates.GateError as exc:
        _append(code_id, envelope, _failure("gate", exc.message))
        raise
    job_id = new_id("vfy")

    async def runner(job: jobs.Job) -> DoneData:
        try:
            record = await _check(job, code_id, envelope, content, url)
        except Exception as exc:  # noqa: BLE001 - every failure is recorded, never a pass
            log.error("locator check failed", exc_info=exc, extra={"session_id": session_id, "job_id": job_id})
            message = f"The Runner result could not be used ({type(exc).__name__}). Verify again."
            record = _append(code_id, envelope, _failure("runner_error", message))
        finally:
            runner_client.cleanup(job_id)
        log.info("locator check recorded", extra={"job_id": job_id, "passed": record.passed})
        return DoneData(result_kind="validation", result_id=code_id, result_version=envelope.version)

    return jobs.start(job_id, session_id, runner)
