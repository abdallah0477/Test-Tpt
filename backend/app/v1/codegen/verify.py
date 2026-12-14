"""Live locator verification of a stored test_code version (Stories 6.4, 6.8).

Pages are checked one at a time, in the Session's inspection context, each with its own members:

    by address    the Runner loads every page's address in turn (the default)
    current page  one chosen page: the Runner counts on the newest tab as the tester left it; the
                  page fails if that tab shows another address (query and fragment ignored) or an
                  unapproved origin

Each run appends one record of kind `live` to validation.jsonl. It carries every page's latest
result for the same content hash and passes only when all pages have been checked and every member
matched exactly one element. Broken members (Story 8.5) are not sent; the record carries a warning
for each instead. Every failure (missing G0, unreachable page, timeout, Runner trouble)
is recorded with its reason. Checks with no element target have no member, so there is nothing to
count for them (AD-13).

The generated code is never run, and nothing on the page is acted on.
"""

import asyncio
import contextlib
import logging
import time
from urllib.parse import urlsplit

from contracts import (
    DoneData,
    JobProgressEvent,
    JobQueuedEvent,
    LocatorCheckResult,
    LocatorToCheck,
    PageCheck,
    PageObject,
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


def _failure(rule: str, message: str) -> list[ValidationProblem]:
    return [ValidationProblem(rule=rule, message=message)]


def _label(content: TestCodeContent, po: PageObject) -> str:
    """Names the page in a problem message; empty for one-page code, where there is nothing to tell apart."""
    if len(content.page_objects) == 1:
        return ""
    return f"Page {content.page_objects.index(po) + 1} ({po.url}): "


def _page_check(
    content: TestCodeContent,
    po: PageObject,
    mode: str,
    problems: list[ValidationProblem],
    **fields,
) -> PageCheck:
    label = _label(content, po)
    # member problems already name their file; the others need the page
    problems = [p if p.member else p.model_copy(update={"message": label + p.message}) for p in problems]
    return PageCheck(
        inspection_id=content.inspection_id_of(po),
        url=po.url,
        mode=mode,
        passed=not problems,
        problems=problems,
        **fields,
    )


def _append(
    code_id: str, envelope: VersionEnvelope, content: TestCodeContent, checked: list[PageCheck]
) -> ValidationRecord:
    """Append the `live` record of one run: these results over every page's latest for this hash.

    Nothing is awaited between reading the previous record and appending, so runs can't lose each
    other's results.
    """
    previous = validate.latest_record(code_id, envelope.version, "live")
    results: dict[str, PageCheck] = {}
    if previous is not None and previous.content_sha256 == envelope.content_sha256:
        results = {p.inspection_id: p for p in previous.pages or []}
    results.update({p.inspection_id: p for p in checked})

    pages: list[PageCheck] = []
    problems: list[ValidationProblem] = []
    for po in content.page_objects:
        page = results.get(content.inspection_id_of(po))
        if page is None:
            message = f"{_label(content, po)}This page has not been checked yet: verify it."
            problems.append(ValidationProblem(rule="not_checked", message=message))
        else:
            pages.append(page)
            problems += page.problems
    counted = [p.counts for p in pages if p.counts is not None]
    times = [p.browser_ms for p in checked if p.browser_ms is not None]
    record = ValidationRecord(
        code_id=code_id,
        version=envelope.version,
        content_sha256=envelope.content_sha256,
        kind="live",
        passed=not problems,
        problems=problems,
        warnings=validate.broken_warnings(content, "live"),
        counts=[c for counts in counted for c in counts] if counted else None,
        final_url=next((p.final_url for p in reversed(checked) if p.final_url), None),
        browser_ms=sum(times) if times else None,  # this run's browser time
        pages=pages,
    )
    store.append_jsonl(validate.validation_path(code_id), record.model_dump(mode="json"))
    return record


def _normal(url: str) -> tuple[str, str, str, str, str]:
    """As the browser would report it: scheme/host case, empty path as `/`."""
    parts = urlsplit(url)
    return parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", parts.query, parts.fragment


def _same_url(a: str, b: str) -> bool:
    return _normal(a) == _normal(b)


def _same_address(a: str, b: str) -> bool:
    """The same page: equal but for query and fragment."""
    return _normal(a)[:3] == _normal(b)[:3]


def _count_problems(
    content: TestCodeContent, po: PageObject, mode: str, result: LocatorCheckResult
) -> list[ValidationProblem]:
    """One `locator_live` problem per member of the page that does not match exactly one element."""
    found = {c.member: c.match_count for c in result.counts}
    hint = ""
    if mode == "address":
        if result.final_url and not _same_url(result.final_url, po.url):
            hint = (
                f" The page redirected to {result.final_url}: if it needs a login, sign in by hand in the "
                "visible browser and verify again."
            )
        hint += (
            " If loading the address doesn't show this page, go to it by hand in the browser and use "
            '"Verify current page".'
        )
    path = f"pages/{po.module}.py"
    text = render_code(content)[path]
    return [
        ValidationProblem(
            file=path,
            line=validate.member_line(text, m.name),
            rule="locator_live",
            message=f"{m.name} matched {found[m.name]} elements on the live page, not exactly 1.{hint}",
            member=m.name,
        )
        for m in po.members
        if not m.broken and found[m.name] != 1
    ]


def _members(po: PageObject) -> list[LocatorToCheck]:
    return [LocatorToCheck(member=m.name, strategy=m.strategy, args=m.args) for m in po.members if not m.broken]


def _origin(url: str | None) -> str | None:
    try:
        return gates.origin_of(url) if url else None
    except ValueError:
        return None


async def _relay(job: jobs.Job, runner_job_id: str) -> None:
    """Pass on the Runner's queued and progress events; its own done/failed only ends the relay."""
    try:
        async with contextlib.aclosing(runner_client.stream_events(runner_job_id)) as events:
            async for event in events:
                if not isinstance(event, JobQueuedEvent | JobProgressEvent):
                    return
                job.emit(event.model_copy(update={"job_id": job.job_id}))
    except runner_client.RunnerError:
        log.info("runner event stream unavailable", extra={"job_id": job.job_id})


async def _check(
    job: jobs.Job, runner_job_id: str, content: TestCodeContent, po: PageObject, mode: str
) -> PageCheck:
    """Send one page's check to the Runner, wait for DONE, and judge what came back."""
    extra = {"session_id": job.session_id, "job_id": runner_job_id}
    members = _members(po)
    pages = content.page_objects
    which = "" if len(pages) == 1 else f"Page {pages.index(po) + 1} of {len(pages)}: "
    job.progress("send", f"{which}Sending {len(members)} locator(s) to the Runner", None, None)
    try:
        if mode == "current":
            await runner_client.verify_current(job.session_id, runner_job_id, members)
        else:
            await runner_client.verify_locators(job.session_id, runner_job_id, po.url, members)
    except gates.GateError as exc:
        return _page_check(content, po, mode, _failure("gate", exc.message))
    except runner_client.RunnerError as exc:
        log.warning("runner unavailable", extra=extra)
        message = f"The Runner service could not start the locator check ({exc.message})."
        return _page_check(content, po, mode, _failure("runner_error", message))

    timeout_ms = get_config().runner.job_timeout_ms
    deadline = time.monotonic() + timeout_ms / 1000
    relay = asyncio.create_task(_relay(job, runner_job_id))
    try:
        while not runner_client.result_ready(runner_job_id):
            if time.monotonic() > deadline:
                log.warning("runner job timed out", extra=extra)
                message = (
                    f"The Runner did not finish within {timeout_ms} ms. Possible causes: a very slow page, "
                    "a long Runner queue, or the Runner stopped."
                )
                return _page_check(content, po, mode, _failure("timeout", message))
            await asyncio.sleep(POLL_INTERVAL_S)
        await asyncio.wait({relay}, timeout=RELAY_DRAIN_S)
    finally:
        relay.cancel()

    result = runner_client.read_check_result(runner_job_id)
    if (result.job_id, result.session_id) != (runner_job_id, job.session_id):
        raise ValueError("result.json belongs to another job")
    final_url = result.final_url
    if mode == "current":
        # the tab was not loaded by the job: check where it is before recording anything about it
        origin = _origin(final_url)
        if origin is not None and origin not in gates.approved_origins(job.session_id):
            message = f"The current page is on {origin}, which is not approved. Nothing on it was recorded."
            return _page_check(content, po, mode, _failure("gate", message), browser_ms=result.browser_ms)
    fields = {"final_url": final_url, "browser_ms": result.browser_ms}
    if result.status != "ok":
        reason = result.reason or f"The locator check ended with {result.status}."
        return _page_check(content, po, mode, _failure(result.status, reason), counts=result.counts, **fields)
    if mode == "current":
        if final_url is None:
            raise ValueError("result.json does not name the current page")
        if not _same_address(final_url, po.url):
            message = (
                f"The browser shows {final_url}, not this page ({po.url}). Go to the page in the browser and "
                "verify again."
            )
            return _page_check(content, po, mode, _failure("address", message), **fields)
    if sorted(c.member for c in result.counts) != sorted(m.member for m in members):
        raise ValueError("result.json does not count every member exactly once")
    problems = _count_problems(content, po, mode, result)
    return _page_check(content, po, mode, problems, counts=result.counts, **fields)


def start(
    code_id: str, envelope: VersionEnvelope, content: TestCodeContent, current_page_of: str | None = None
) -> jobs.Job:
    """Start the background verification of one version: every page by address, or the page of
    `current_page_of` on the current tab. Loading needs G0 for every page's origin; without it:
    record it, then raise GateError."""
    session_id = envelope.session_id
    mode = "address" if current_page_of is None else "current"
    pages = [po for po in content.page_objects if current_page_of in (None, content.inspection_id_of(po))]
    if mode == "address":
        refused: list[PageCheck] = []
        error: gates.GateError | None = None
        for po in pages:
            try:
                gates.require("runner.load_url", session_id, po.url)
            except gates.GateError as exc:
                error = error or exc
                refused.append(_page_check(content, po, mode, _failure("gate", exc.message)))
        if error is not None:
            _append(code_id, envelope, content, refused)
            raise error
    job_id = new_id("vfy")

    async def runner(job: jobs.Job) -> DoneData:
        checked: list[PageCheck] = []
        for i, po in enumerate(pages):
            runner_job_id = job_id if i == 0 else new_id("vfy")
            try:
                checked.append(await _check(job, runner_job_id, content, po, mode))
            except Exception as exc:  # noqa: BLE001 - every failure is recorded, never a pass
                extra = {"session_id": session_id, "job_id": runner_job_id}
                log.error("locator check failed", exc_info=exc, extra=extra)
                message = f"The Runner result could not be used ({type(exc).__name__}). Verify again."
                checked.append(_page_check(content, po, mode, _failure("runner_error", message)))
            finally:
                runner_client.cleanup(runner_job_id)
        record = _append(code_id, envelope, content, checked)
        log.info("locator check recorded", extra={"job_id": job_id, "passed": record.passed})
        return DoneData(result_kind="validation", result_id=code_id, result_version=envelope.version)

    return jobs.start(job_id, session_id, runner)
