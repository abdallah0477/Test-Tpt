"""Runner-owned conftest of a test run (Story 7.1, AD-19). app/run_tests.py copies it into the job
folder as conftest.py; generated code brings no fixtures of its own.

It runs inside the test subprocess and reads RUNNER_TEST_SPEC (a JSON file) for where the test is,
which origins it may use and where to report:

    started_path     created when the test body starts: the per-test limit counts from here
    line_path        the test file line being executed, so even a killed test can name its step
    result_path      {status, duration_ms, line, message, stack}, after the body and after teardown
    screenshot_path  end-of-test screenshot of the newest tab
    trace_path       Playwright trace
    login_fd         only when the run reuses the manual login (Story 7.2): a pipe with its storage
                     state, read once into memory; no trace is recorded then

Every test gets a fresh context with the inspection settings. Requests to other origins are
aborted, and a test whose page lands on one (a redirect passes the route handler) fails.
"""

import json
import os
import sys
import time
import traceback
from functools import cache
from pathlib import Path

import pytest
from playwright.sync_api import Error as PlaywrightError

from app.inspect_page import DEFAULT_TIMEOUT_MS, context_options, is_page_navigation, origin_of

SPEC = json.loads(Path(os.environ["RUNNER_TEST_SPEC"]).read_text(encoding="utf-8"))
ALLOWED = {o for o in (origin_of(x) for x in SPEC["allowed_origins"]) if o}
TEST_FILE = os.path.realpath(Path(__file__).parent / SPEC["test_file"])
MAX_MESSAGE = 4000
MAX_STACK = 8000
MIN_SECRET = 8  # shorter stored values ("1", "true") are not secrets, and hiding them garbles messages


def _read_login() -> dict | None:
    """The tester's cookies and local storage. Closed at once, so the browser never inherits the pipe."""
    if "login_fd" not in SPEC:
        return None
    with os.fdopen(SPEC["login_fd"], "rb") as pipe:
        return json.loads(pipe.read())


LOGIN = _read_login()
SECRETS = sorted(  # longest first, so a value inside another one leaves nothing behind
    (
        value
        for value in (
            [c["value"] for c in LOGIN["cookies"]]
            + [item["value"] for o in LOGIN["origins"] for item in o["localStorage"]]
            if LOGIN
            else []
        )
        if len(value) >= MIN_SECRET
    ),
    key=len,
    reverse=True,
)


def _hide(text: str) -> str:
    """A failure message can quote the page or the address, and with them a stored value."""
    for value in SECRETS:
        text = text.replace(value, "[hidden]")
    return text


_line: int | None = None
_offsite: dict[str, int | None] = {}  # unapproved origin a page went to -> the line being run then
_report: dict = {"status": "passed", "duration_ms": 0, "line": None, "message": None, "stack": None}


def _landed(url: str) -> None:
    origin = origin_of(url)
    if origin is not None and origin not in ALLOWED:
        _offsite.setdefault(origin, _line)


@cache
def _is_test_file(filename: str) -> bool:
    return os.path.realpath(filename) == TEST_FILE


def _trace_lines(frame, event, arg):
    if not _is_test_file(frame.f_code.co_filename):
        return None

    def local(frame, event, arg):
        global _line
        if event == "line":
            _line = frame.f_lineno
            Path(SPEC["line_path"]).write_text(str(_line), encoding="utf-8")
        return local

    return local


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args):
    width, height = SPEC["viewport"]
    return {**browser_type_launch_args, "args": ["--window-position=0,0", f"--window-size={width},{height + 120}"]}


@pytest.fixture
def context(browser):
    context = browser.new_context(**context_options(*SPEC["viewport"]), storage_state=LOGIN)

    def guard(route, request):
        origin = origin_of(request.url)
        if origin is None or origin in ALLOWED:
            route.continue_()
        else:
            route.abort("blockedbyclient")

    def guard_socket(ws):
        if origin_of(ws.url) in ALLOWED:
            ws.connect_to_server()
        else:
            ws.close()

    def watch(request):  # sees every redirect hop, unlike the route handler
        if is_page_navigation(request):
            _landed(request.url)

    context.route("**/*", guard)
    context.route_web_socket("**/*", guard_socket)
    context.on("request", watch)
    context.set_default_timeout(DEFAULT_TIMEOUT_MS)
    if LOGIN is None:  # a trace records cookies and request headers
        context.tracing.start(screenshots=True, snapshots=True)
    yield context
    pages = [p for p in context.pages if not p.is_closed()]
    if pages:
        try:
            pages[-1].screenshot(path=SPEC["screenshot_path"], full_page=True)
        except PlaywrightError:
            pass  # the run records that there is no screenshot
    if LOGIN is None:
        try:
            context.tracing.stop(path=SPEC["trace_path"])
        except PlaywrightError:
            pass
    context.close()


def _check_pages(context) -> None:
    """Where every tab ended up, once whatever the last step started has loaded."""
    for page in context.pages:
        try:
            page.wait_for_load_state("load", timeout=5000)
        except PlaywrightError:
            pass
        _landed(page.url)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    Path(SPEC["started_path"]).write_text("", encoding="utf-8")
    error: BaseException | None = None
    sys.settrace(_trace_lines)
    try:
        yield
    except BaseException as exc:
        error = exc
    finally:
        sys.settrace(None)
    if "context" in item.funcargs:
        _check_pages(item.funcargs["context"])
    if _offsite:
        message = f"The page went to {', '.join(_offsite)}, which is not an approved origin."
        if error is not None:
            message += f"\nThe test then failed: {error}"
        raise AssertionError(message) from error
    if error is not None:
        raise error


def _write() -> None:
    path = Path(SPEC["result_path"])
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(_report), encoding="utf-8")
    os.replace(tmp, path)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if call.when == "call":
        _report["duration_ms"] = int(call.duration * 1000)
    if report.failed and _report["status"] == "passed":
        error = call.excinfo.value
        failed = call.when == "call" and isinstance(error, AssertionError | PlaywrightError)
        _report["status"] = "failed" if failed else "error"
        _report["message"] = _hide(str(error) or type(error).__name__)[:MAX_MESSAGE]
        _report["stack"] = _hide("".join(traceback.format_exception(error)))[-MAX_STACK:]
        _report["line"] = next((line for line in _offsite.values() if line), _line)
    elif report.skipped:
        _report["status"] = "error"
        _report["message"] = "The test was skipped."
    if call.when == "call" or report.failed:
        _report["written_at"] = time.time()
        _write()
    return report
