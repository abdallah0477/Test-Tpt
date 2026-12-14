"""The single worker thread: a FIFO queue of jobs, run one at a time (AD-19).

Playwright's sync API is used only in this thread. The thread owns the browser
and one long-lived BrowserContext per session_id (AD-20), so a manual login in
the visible browser is still there for /reinspect.

Every context gets a route on "**/*" that aborts requests whose origin is not in
the session's allowed origins (AD-15). The allowed list is replaced by each job.

The browser stays usable by hand between jobs (Story 6.7). Playwright's sync API runs
route handlers only while the thread is inside a Playwright call, so an idle worker keeps
waiting inside one (`_pump`); without that a clicked link would hang until the next job.
"""

import functools
import logging
import queue
import shutil
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from contracts import (
    AllowOriginsRequest,
    DoneData,
    ErrorBody,
    FailedData,
    Inspection,
    InspectionResult,
    InspectionStatus,
    InspectRequest,
    JobDoneEvent,
    JobFailedEvent,
    JobProgressEvent,
    JobQueuedEvent,
    LocatorCheckResult,
    LoginCheckRequest,
    ProgressData,
    QueuedData,
    RunResult,
    RunTestsRequest,
    VerifyLocatorsRequest,
    utc_now,
)
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from app import exchange, run_tests
from app.config import Settings
from app.events import EventBus
from app.inspect_page import (
    DEFAULT_TIMEOUT_MS,
    Emit,
    JobDeadline,
    SessionState,
    context_options,
    inspect,
    inspect_current,
    is_page_navigation,
    origin_of,
)
from app.verify_page import verify_page

log = logging.getLogger("runner")

IDLE_PUMP_MS = 50  # how long one idle wait lasts; a queued job starts at most this much later
UNQUEUED = ("close", "allow", "login")  # jobs without a job_id: not counted as waiting


@dataclass
class Job:
    kind: str  # "inspect", "reinspect", "current", "verify", "run", "allow", "login" or "close"
    request: Any
    future: Future = field(default_factory=Future)


@dataclass
class SessionContext:
    context: Any
    state: SessionState


class Worker:
    def __init__(self, settings: Settings, bus: EventBus) -> None:
        self.settings = settings
        self.bus = bus
        self._queue: queue.Queue[Job | None] = queue.Queue()
        self._lock = threading.Lock()
        self._waiting: list[str] = []  # job ids queued or running, in order
        self._thread = threading.Thread(target=self._run, name="runner-worker", daemon=True)
        self._browser: Any = None
        self._contexts: dict[str, SessionContext] = {}
        self._busy = False
        self._dialogs: list[Any] = []  # dialogs the tester has in front of them

    # ---------------------------------------------------------------- called from the API

    def start(self) -> None:
        self._thread.start()

    def stop(self, timeout: float = 15) -> None:
        self._queue.put(None)
        self._thread.join(timeout)

    def is_known(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._waiting

    def submit_inspect(
        self, kind: str, request: InspectRequest | VerifyLocatorsRequest | RunTestsRequest
    ) -> tuple[int, Future]:
        """Queue an inspection, a locator check ("verify") or a test run ("run"); returns (jobs ahead,
        a future resolved when done)."""
        with self._lock:
            position = len(self._waiting)
            self._waiting.append(request.job_id)
        self.bus.publish(JobQueuedEvent(job_id=request.job_id, step="queued", data=QueuedData(position=position)))
        job = Job(kind, request)
        self._queue.put(job)
        return position, job.future

    def submit_close(self, session_id: str) -> Future:
        job = Job("close", session_id)
        self._queue.put(job)
        return job.future

    def submit_allow(self, request: AllowOriginsRequest) -> Future:
        job = Job("allow", request)
        self._queue.put(job)
        return job.future

    def submit_has_login(self, request: LoginCheckRequest) -> Future:
        job = Job("login", request)
        self._queue.put(job)
        return job.future

    def blocked_origins(self, session_id: str) -> list[str]:
        """Origins page navigations were blocked for and that are still not allowed, oldest first."""
        session = self._contexts.get(session_id)
        if session is None:
            return []
        return [o for o in list(session.state.blocked_pages) if o not in session.state.allowed]

    def session_ids(self) -> list[str]:
        return sorted(self._contexts)

    # ---------------------------------------------------------------- worker thread

    def _run(self) -> None:
        with sync_playwright() as playwright:
            self._playwright = playwright
            while True:
                job = self._next_job()
                if job is None:
                    break
                self._busy = True
                self._dismiss_dialogs()  # an open dialog would block every call on its page
                try:
                    if job.kind == "close":
                        job.future.set_result(self._close(job.request))
                    elif job.kind == "allow":
                        job.future.set_result(self._allow(job.request))
                    elif job.kind == "login":
                        job.future.set_result(self._has_login(job.request))
                    elif job.kind == "verify":
                        self._verify_job(job)
                        job.future.set_result(True)
                    elif job.kind == "run":
                        self._run_job(job)
                        job.future.set_result(True)
                    else:
                        self._inspect_job(job)
                        job.future.set_result(True)
                except Exception as error:  # never let one job kill the worker
                    log.exception("job failed")
                    job.future.set_exception(error)
                finally:
                    self._busy = False
                    if job.kind not in UNQUEUED:
                        with self._lock:
                            self._waiting.remove(job.request.job_id)
            for session in list(self._contexts.values()):
                _quietly(session.context.close)
            if self._browser is not None:
                _quietly(self._browser.close)

    def _next_job(self) -> Job | None:
        while True:
            try:
                return self._queue.get_nowait()
            except queue.Empty:
                if not self._pump():
                    try:
                        return self._queue.get(timeout=IDLE_PUMP_MS / 1000)
                    except queue.Empty:
                        pass

    def _pump(self) -> bool:
        """Serve the browser's events (route handlers above all) for a moment; False with no open page."""
        for session in list(self._contexts.values()):
            try:
                pages = session.context.pages
                if pages:
                    pages[-1].wait_for_timeout(IDLE_PUMP_MS)
                    return True
            except PlaywrightError:
                continue  # the tab or browser was closed by hand while waiting
        return False

    def _on_dialog(self, dialog: Any) -> None:
        """During a job dialogs are dismissed, as Playwright does by default; between jobs they
        are the tester's to answer."""
        if self._busy:
            _quietly(dialog.dismiss)
        else:
            self._dialogs.append(dialog)

    def _dismiss_dialogs(self) -> None:
        for dialog in self._dialogs:
            _quietly(dialog.dismiss)  # fails harmlessly for a dialog already answered
        self._dialogs.clear()

    def _ensure_browser(self) -> Any:
        if self._browser is None or not self._browser.is_connected():
            self._contexts.clear()  # contexts died with the old browser
            width, height = self.settings.viewport_width, self.settings.viewport_height
            self._browser = self._playwright.chromium.launch(
                headless=self.settings.headless,
                args=["--window-position=0,0", f"--window-size={width},{height + 120}"],
            )
        return self._browser

    def _session(self, session_id: str, allowed_origins: list[str]) -> tuple[SessionContext, bool]:
        """The session's long-lived context, created on first use. Returns (context, reused)."""
        browser = self._ensure_browser()
        allowed = {o for o in (origin_of(x) for x in allowed_origins) if o}
        existing = self._contexts.get(session_id)
        if existing is not None:
            existing.state.allowed = allowed
            return existing, True

        state = SessionState(allowed=allowed)
        context = browser.new_context(**context_options(self.settings.viewport_width, self.settings.viewport_height))

        def guard(route: Any, request: Any) -> None:
            origin = origin_of(request.url)
            if origin is None or origin in state.allowed:
                route.continue_()
            else:
                state.blocked.append(origin)
                if is_page_navigation(request):
                    state.blocked_pages[origin] = None
                route.abort("blockedbyclient")

        def guard_socket(ws: Any) -> None:
            if origin_of(ws.url) in state.allowed:
                ws.connect_to_server()
            else:
                state.blocked.append(str(origin_of(ws.url)))
                ws.close()

        context.route("**/*", guard)
        context.route_web_socket("**/*", guard_socket)
        context.on("dialog", self._on_dialog)
        context.set_default_timeout(DEFAULT_TIMEOUT_MS)
        session = SessionContext(context, state)
        self._contexts[session_id] = session
        return session, False

    def _close(self, session_id: str) -> bool:
        session = self._contexts.pop(session_id, None)
        if session is None:
            return False
        _quietly(session.context.close)
        return True

    def _allow(self, request: AllowOriginsRequest) -> bool:
        """Take newly approved origins into the open context, without any job loading a page."""
        session = self._contexts.get(request.session_id)
        if session is None:
            return False
        session.state.allowed = {o for o in (origin_of(x) for x in request.allowed_origins) if o}
        for origin in session.state.allowed:
            session.state.blocked_pages.pop(origin, None)
        return True

    def _storage_state(self, session_id: str) -> dict | None:
        """Cookies and local storage of the session's inspection context, which is only read; None
        without one. Login data: hold it in memory only, never log or store it."""
        session = self._contexts.get(session_id)
        if session is None or not self._browser.is_connected():
            return None
        try:
            return session.context.storage_state()
        except PlaywrightError:
            return None  # the browser was closed by hand

    def _has_login(self, request: LoginCheckRequest) -> bool:
        state = self._storage_state(request.session_id)
        return run_tests.login_for(state, request.origins, request.origins) is not None

    def _current_page(self, request: InspectRequest, out_dir: Path, emit: Emit) -> InspectionResult:
        """Inspect the newest open tab of the Session's browser; nothing is created or loaded."""
        session = self._contexts.get(request.session_id)
        pages = session.context.pages if session is not None and self._browser.is_connected() else []
        if not pages:
            return InspectionResult(
                inspection=Inspection(
                    inspection_id=request.job_id,
                    session_id=request.session_id,
                    requested_url="",
                    captured_at=utc_now(),
                    status=InspectionStatus.unreachable,
                    reason="No page is open in this session's browser. Inspect a URL first.",
                ),
                current_page=True,
            )
        session.state.allowed = {o for o in (origin_of(x) for x in request.allowed_origins) if o}
        return inspect_current(
            pages[-1],
            job_id=request.job_id,
            session_id=request.session_id,
            load_timeout_ms=request.load_timeout_ms,
            out_dir=out_dir,
            state=session.state,
            emit=emit,
            deadline=JobDeadline(self.settings.job_timeout_ms),
            max_crops=self.settings.max_crops,
        )

    def _load_and_inspect(self, job: Job, out_dir: Path, emit: Emit) -> InspectionResult:
        request: InspectRequest = job.request
        session, reused = self._session(request.session_id, request.allowed_origins)
        if job.kind == "reinspect":
            emit("load", "Reusing the session's browser" if reused else "No earlier browser; starting a new one")
        page = session.context.pages[0] if session.context.pages else session.context.new_page()
        return inspect(
            page,
            job_id=request.job_id,
            session_id=request.session_id,
            url=request.url,
            load_timeout_ms=request.load_timeout_ms,
            out_dir=out_dir,
            state=session.state,
            emit=emit,
            deadline=JobDeadline(self.settings.job_timeout_ms),
            max_crops=self.settings.max_crops,
        )

    def _inspect_job(self, job: Job) -> None:
        request: InspectRequest = job.request
        job_id = request.job_id
        out_dir = self._fresh_out_dir(job_id)
        emit = self._emitter(job_id)

        log.info("job started", extra={"job_id": job_id, "session_id": request.session_id})
        try:
            if job.kind == "current":
                result = self._current_page(request, out_dir, emit)
            else:
                result = self._load_and_inspect(job, out_dir, emit)
        except Exception as error:
            log.exception("inspection crashed", extra={"job_id": job_id})
            # Still write a result and DONE so the backend never waits for nothing.
            result = InspectionResult(
                inspection=Inspection(
                    inspection_id=job_id,
                    session_id=request.session_id,
                    requested_url=request.url,
                    captured_at=utc_now(),
                    status=InspectionStatus.unreachable,
                    reason=f"The Runner failed while inspecting ({type(error).__name__}). Retry the inspection.",
                ),
                current_page=job.kind == "current",
            )
            exchange.write_json(out_dir / "result.json", result)
            exchange.write_done(out_dir)
            body = ErrorBody(code="runner_error", message=f"{type(error).__name__}: {error}"[:500])
            self.bus.publish(JobFailedEvent(job_id=job_id, step="done", data=FailedData(error=body)))
            return

        exchange.write_json(out_dir / "result.json", result)
        exchange.write_done(out_dir)
        status = result.inspection.status
        log.info("job done", extra={"job_id": job_id, "status": status.value})
        self.bus.publish(
            JobDoneEvent(
                job_id=job_id,
                step="done",
                data=DoneData(result_kind="inspection", result_id=job_id, inspection_status=status),
            )
        )

    def _verify_job(self, job: Job) -> None:
        request: VerifyLocatorsRequest = job.request
        job_id = request.job_id
        out_dir = self._fresh_out_dir(job_id)
        crash: Exception | None = None

        log.info("job started", extra={"job_id": job_id, "session_id": request.session_id})
        try:
            result = self._verify(request)
        except Exception as error:
            log.exception("locator check crashed", extra={"job_id": job_id})
            crash = error
            # Still write a result and DONE so the backend never waits for nothing.
            result = LocatorCheckResult(
                job_id=job_id,
                session_id=request.session_id,
                browser_ms=0,
                status="runner_error",
                reason=f"The Runner failed while checking locators ({type(error).__name__}). Verify again.",
            )

        exchange.write_json(out_dir / "result.json", result)
        exchange.write_done(out_dir)
        if crash is not None:
            body = ErrorBody(code="runner_error", message=f"{type(crash).__name__}: {crash}"[:500])
            self.bus.publish(JobFailedEvent(job_id=job_id, step="done", data=FailedData(error=body)))
            return
        log.info("job done", extra={"job_id": job_id, "status": result.status})
        self.bus.publish(
            JobDoneEvent(job_id=job_id, step="done", data=DoneData(result_kind="locator_check", result_id=job_id))
        )

    def _verify(self, request: VerifyLocatorsRequest) -> LocatorCheckResult:
        """Count on the loaded address, or (current_page) on the newest open tab, creating and loading nothing."""
        if request.current_page:
            session = self._contexts.get(request.session_id)
            pages = session.context.pages if session is not None and self._browser.is_connected() else []
            if not pages:
                return LocatorCheckResult(
                    job_id=request.job_id,
                    session_id=request.session_id,
                    browser_ms=0,
                    status="unreachable",
                    reason="No page is open in this session's browser. Inspect a URL first.",
                )
            session.state.allowed = {o for o in (origin_of(x) for x in request.allowed_origins) if o}
            page = pages[-1]
        else:
            session, _ = self._session(request.session_id, request.allowed_origins)
            page = session.context.pages[0] if session.context.pages else session.context.new_page()
        return verify_page(
            page,
            job_id=request.job_id,
            session_id=request.session_id,
            url=request.url,
            to_check=request.locators,
            load_timeout_ms=request.load_timeout_ms,
            state=session.state,
            emit=self._emitter(request.job_id),
            deadline=JobDeadline(self.settings.job_timeout_ms),
            current_page=request.current_page,
        )

    def _run_job(self, job: Job) -> None:
        """Test subprocesses use their own browsers: the Session contexts and their logins stay."""
        request: RunTestsRequest = job.request
        job_id = request.job_id
        out_dir = self._fresh_out_dir(job_id)
        crash: Exception | None = None

        def progress(message: str, done: int, total: int) -> None:
            data = ProgressData(message=message, done=done, total=total)
            self.bus.publish(JobProgressEvent(job_id=job_id, step="test", data=data))

        def wait() -> None:
            if not self._pump():  # keeps the inspection browser usable by hand meanwhile
                time.sleep(IDLE_PUMP_MS / 1000)

        log.info("job started", extra={"job_id": job_id, "session_id": request.session_id})
        try:
            read_login = functools.partial(self._storage_state, request.session_id)
            result = run_tests.run(request, self.settings, out_dir, progress, wait, read_login)
        except Exception as error:
            log.exception("test run crashed", extra={"job_id": job_id})
            crash = error
            # Still write a result and DONE so the backend never waits for nothing.
            result = RunResult(
                run_id=job_id,
                code_id=request.code_id,
                version=request.version,
                content_sha256=request.content_sha256,
                status="failed",
                reason=f"The Runner failed while running the tests ({type(error).__name__}).",
                browser_ms=0,
                started_at=utc_now(),
            )

        exchange.write_json(out_dir / "result.json", result)
        exchange.write_done(out_dir)
        if crash is not None:
            body = ErrorBody(code="runner_error", message=f"{type(crash).__name__}: {crash}"[:500])
            self.bus.publish(JobFailedEvent(job_id=job_id, step="done", data=FailedData(error=body)))
            return
        log.info("job done", extra={"job_id": job_id, "status": result.status})
        self.bus.publish(JobDoneEvent(job_id=job_id, step="done", data=DoneData(result_kind="run", result_id=job_id)))

    def _fresh_out_dir(self, job_id: str) -> Path:
        out_dir = exchange.job_dir(self.settings.exchange_dir, job_id)
        if out_dir.exists():
            shutil.rmtree(out_dir)  # leftovers of a crashed attempt; DONE was never written
        out_dir.mkdir(parents=True)
        return out_dir

    def _emitter(self, job_id: str) -> Emit:
        def emit(step: str, message: str) -> None:
            self.bus.publish(JobProgressEvent(job_id=job_id, step=step, data=ProgressData(message=message)))

        return emit


def _quietly(fn: Any) -> None:
    try:
        fn()
    except Exception:
        pass
