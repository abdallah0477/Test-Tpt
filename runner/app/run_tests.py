"""One test run (Story 7.1, AD-19): run the approved test files with pytest, one subprocess per test.

    tests/{run_id}/    written by the backend: the rendered files and manifest.json. Only read here.
    out/{run_id}/      cases/{tc_id}.png and .zip; the worker writes result.json and DONE

The files are read once, checked against the manifest (itself checked against the hash in the
request) and written to a private folder under /tmp, so what runs is what was checked. A mismatch
runs nothing: the result then has a reason and no cases.

One subprocess per test, so a hung or crashed test costs only itself. Its environment holds only
what a browser needs; job_conftest.py, copied in as conftest.py, owns the fixtures.

A run that reuses the manual login (Story 7.2) copies it once, at its start, and hands each test
the same copy through an inherited pipe (Linux). It is never written to a file, an environment
variable, an argument or a log; such a run keeps no trace and no process output.
"""

import hashlib
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from contracts import ManifestCase, RunCase, RunManifest, RunResult, RunTestsRequest, utc_now

from app.config import Settings
from app.inspect_page import origin_of

log = logging.getLogger("runner")

RUNNER_ROOT = Path(__file__).resolve().parents[1]  # so conftest.py can import app.*
CONFTEST = Path(__file__).with_name("job_conftest.py")
SAFE_FILE = re.compile(r"^(pages|tests)/[a-z0-9_]+\.py$")
KEPT_ENV = (
    "PATH",
    "HOME",
    "DISPLAY",
    "LANG",
    "PLAYWRIGHT_BROWSERS_PATH",
    # needed to start a browser when the Runner runs natively on Windows
    "SYSTEMROOT",
    "USERPROFILE",
    "LOCALAPPDATA",
)
START_LIMIT_S = 60  # python, pytest and the browser, before the test body
TEARDOWN_LIMIT_S = 30  # screenshot, trace and closing, after it
LOG_TAIL = 4000
NO_TRACE_NOTE = "No trace: this run reused your login, and a trace would record it."

Progress = Callable[[str, int, int], None]  # (message, tests done, tests in total)


class Refused(Exception):
    """The job folder is not what the backend asked to run."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_job(exchange_dir: Path, request: RunTestsRequest) -> tuple[RunManifest, dict[str, bytes]]:
    """tests/{job_id}/ as the manifest describes it; Refused when anything differs."""
    folder = exchange_dir / "tests" / request.job_id
    try:
        payload = (folder / "manifest.json").read_bytes()
        if _sha256(payload) != request.manifest_sha256:
            raise Refused("manifest.json does not match its hash")
        manifest = RunManifest.model_validate_json(payload)
        expected = (request.job_id, request.code_id, request.version, request.content_sha256)
        if (manifest.run_id, manifest.code_id, manifest.version, manifest.content_sha256) != expected:
            raise Refused("manifest.json describes another run or code version")
        if (manifest.test_timeout_ms, manifest.run_timeout_ms) != (request.test_timeout_ms, request.run_timeout_ms):
            raise Refused("manifest.json has other time limits")
        if manifest.reuse_login != request.reuse_login:
            raise Refused("manifest.json says otherwise about reusing the login")
        files = {}
        for path, digest in manifest.files.items():
            if not SAFE_FILE.match(path):
                raise Refused(f"{path!r} is not a test file")
            files[path] = (folder / path).read_bytes()
            if _sha256(files[path]) != digest:
                raise Refused(f"{path} does not match its hash")
        if any(case.file not in files for case in manifest.cases):
            raise Refused("a test names a file that is not in the manifest")
    except (OSError, ValueError) as error:
        raise Refused(f"the job folder could not be read ({type(error).__name__})") from error
    return manifest, files


def login_for(state: dict | None, origins: list[str], needed: list[str]) -> dict | None:
    """The part of a browser's storage state that belongs to `origins`: the cookies those hosts get
    and their local storage, as new_context(storage_state=) takes it. None when it holds nothing for
    any of the `needed` origins."""
    if state is None:
        return None

    def hosts(urls: list[str]) -> set[str]:
        return {urlsplit(o).hostname for o in map(origin_of, urls) if o}

    def cookie_of(cookie: dict, names: set[str]) -> bool:
        domain = cookie["domain"].lower().strip("[]")
        if not domain.startswith("."):
            return domain in names  # a host-only cookie
        return any(name == domain[1:] or name.endswith(domain) for name in names)

    def part(urls: list[str]) -> dict:
        names, wanted = hosts(urls), {origin_of(x) for x in urls} - {None}
        return {
            "cookies": [c for c in state.get("cookies", []) if cookie_of(c, names)],
            "origins": [o for o in state.get("origins", []) if origin_of(o["origin"]) in wanted and o["localStorage"]],
        }

    required = part(needed)
    return part(origins) if required["cookies"] or required["origins"] else None


def run(
    request: RunTestsRequest,
    settings: Settings,
    out_dir: Path,
    progress: Progress,
    wait: Callable[[], None],
    read_login: Callable[[], dict | None] = lambda: None,
) -> RunResult:
    """Run every test of the job. `wait` is called while a test runs (a short pause that keeps the
    Runner's inspection browser served). `read_login` returns the storage state of the session's
    inspection browser; it is called once, and only when the run reuses the login."""
    started_at = utc_now()
    start = time.monotonic()

    def result(cases: list[RunCase], reason: str | None = None) -> RunResult:
        passed = reason is None and all(c.status == "passed" for c in cases)
        return RunResult(
            run_id=request.job_id,
            code_id=request.code_id,
            version=request.version,
            content_sha256=request.content_sha256,
            status="passed" if passed else "failed",
            reason=reason,
            cases=cases,
            browser_ms=int((time.monotonic() - start) * 1000) if cases else 0,
            started_at=started_at,
            login_reused=login is not None and bool(cases),
        )

    login: bytes | None = None  # secret: in memory and the tests' pipes only
    try:
        manifest, files = load_job(settings.exchange_dir, request)
        if manifest.reuse_login:
            if os.name == "nt":
                raise Refused("reusing the login needs the Linux Runner")
            state = login_for(read_login(), manifest.allowed_origins, manifest.login_origins)
            if state is None:
                raise Refused("there is no login to reuse; sign in by hand in the browser first")
            login = json.dumps(state).encode("utf-8")
    except Refused as error:
        log.warning("run refused", extra={"job_id": request.job_id})
        return result([], f"The Runner refused the job and ran nothing: {error}.")

    deadline = start + manifest.run_timeout_ms / 1000
    cases: list[RunCase] = []
    out_of_time = False
    (out_dir / "cases").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="run_", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp) / "job"
        for path, data in files.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        shutil.copyfile(CONFTEST, root / "conftest.py")
        (root / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
        total = len(manifest.cases)
        for done, case in enumerate(manifest.cases):
            if time.monotonic() >= deadline:
                out_of_time = True
                cases.append(
                    _case(case, "timeout", message="Not run: the run reached its time limit.", note="Not run.")
                )
                continue
            progress(f"Running test {done + 1} of {total}: {case.test_name}", done, total)
            work = Path(tmp) / case.tc_id
            try:
                outcome, hit_limit = _run_case(case, manifest, settings, root, work, out_dir, deadline, wait, login)
                out_of_time = out_of_time or hit_limit
            except Exception as error:  # one test never loses the others' results
                log.exception("test could not be run", extra={"job_id": request.job_id})
                message = f"The Runner could not run this test ({type(error).__name__})."
                outcome = _case(case, "error", message=message, note="No screenshot or trace.")
            finally:
                shutil.rmtree(work, ignore_errors=True)  # /tmp is small; a killed browser leaves its profile
            cases.append(outcome)
    if login is not None:
        for outcome in cases:
            outcome.note = " ".join(filter(None, [outcome.note, NO_TRACE_NOTE]))
    reason = f"The run reached its time limit of {manifest.run_timeout_ms} ms." if out_of_time else None
    return result(cases, reason)


def _case(case: ManifestCase, status: str, **fields) -> RunCase:
    return RunCase(tc_id=case.tc_id, test_name=case.test_name, status=status, duration_ms=fields.pop("ms", 0), **fields)


def _run_case(
    case: ManifestCase,
    manifest: RunManifest,
    settings: Settings,
    root: Path,
    work: Path,
    out_dir: Path,
    run_deadline: float,
    wait: Callable[[], None],
    login: bytes | None,
) -> tuple[RunCase, bool]:
    """One pytest subprocess. Returns the case and whether it was stopped by the run's limit."""
    (work / "tmp").mkdir(parents=True)
    paths = {name: work / name for name in ("started", "line", "result.json", "screenshot.png", "trace.zip")}
    spec = {
        "test_file": case.file,
        "allowed_origins": manifest.allowed_origins,
        "viewport": [settings.viewport_width, settings.viewport_height],
        "started_path": str(paths["started"]),
        "line_path": str(paths["line"]),
        "result_path": str(paths["result.json"]),
        "screenshot_path": str(paths["screenshot.png"]),
        "trace_path": str(paths["trace.zip"]),
    }
    reading, writing = (None, None) if login is None else os.pipe()
    if reading is not None:
        spec["login_fd"] = reading  # only the number: the login itself goes through the pipe
    (work / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
    env = {name: os.environ[name] for name in KEPT_ENV if name in os.environ}
    env.update(
        PYTHONPATH=os.pathsep.join([str(root), str(RUNNER_ROOT)]),
        PYTHONDONTWRITEBYTECODE="1",
        RUNNER_TEST_SPEC=str(work / "spec.json"),
        TMPDIR=str(work / "tmp"),
        TEMP=str(work / "tmp"),
        TMP=str(work / "tmp"),
    )
    command = [sys.executable, "-m", "pytest", f"{case.file}::{case.test_name}", "-q"]
    command += ["-c", "pytest.ini", "--rootdir", str(root), "-p", "no:cacheprovider"]
    command += ["--browser", "chromium", "--output", str(work / "output")]
    if not settings.headless:
        command.append("--headed")
    if settings.slow_mo_ms:
        command += ["--slowmo", str(settings.slow_mo_ms)]

    # Output of a failing test can quote anything the browser holds, so with a login none is kept.
    log_path = work / "pytest.log" if login is None else Path(os.devnull)
    sender = None
    with log_path.open("wb") as output:
        try:
            process = subprocess.Popen(
                command,
                cwd=root,
                env=env,
                stdout=output,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                pass_fds=() if reading is None else (reading,),
            )
        except BaseException:
            if writing is not None:
                os.close(writing)
            raise
        finally:
            if reading is not None:
                os.close(reading)  # the test process has its own copy
        try:
            if writing is not None:
                # a thread: a login larger than the pipe's buffer is written as the test reads it
                sender = threading.Thread(target=_send, args=(writing, login), daemon=True)
                sender.start()
            stopped, body_started = _watch(process, paths, manifest.test_timeout_ms / 1000, run_deadline, wait)
        finally:
            _kill_tree(process)
            if sender is not None:
                sender.join(timeout=10)

    report = _read_report(paths["result.json"])
    elapsed_ms = 0 if body_started is None else int((time.monotonic() - body_started) * 1000)
    note = None
    if report is None:
        line = _read_line(paths["line"])
        if stopped == "test":
            status, message = "timeout", f"The test did not finish within {manifest.test_timeout_ms} ms."
        elif stopped == "run":
            status, message = "timeout", "The test was stopped because the run reached its time limit."
        elif stopped == "start":
            status, message = "error", f"The test browser did not start within {START_LIMIT_S} s."
        else:
            status, message = "error", f"The test process ended without a result (exit code {process.returncode})."
        stack = None
        if login is None:
            stack = log_path.read_text(encoding="utf-8", errors="replace")[-LOG_TAIL:] or None
        report = {"status": status, "duration_ms": elapsed_ms, "line": line, "message": message, "stack": stack}
        note = "The test did not finish normally."
    elif stopped is not None:
        note = "The browser did not close in time and was stopped."
    elif report["status"] == "passed" and process.returncode != 0:
        report["status"] = "error"
        report["message"] = f"The test process failed after the test (exit code {process.returncode})."

    evidence = {}
    kinds = [("screenshot", paths["screenshot.png"], "png", lambda p: p.stat().st_size > 0)]
    if login is None:
        kinds.append(("trace", paths["trace.zip"], "zip", zipfile.is_zipfile))
    for name, source, suffix, usable in kinds:
        if source.is_file() and usable(source):
            evidence[name] = f"cases/{case.tc_id}.{suffix}"
            shutil.move(source, out_dir / evidence[name])
    missing = [name for name, *_ in kinds if name not in evidence]
    if missing:
        note = " ".join(filter(None, [note, f"No {' or '.join(missing)} could be saved."]))

    line = report["line"]
    outcome = _case(
        case,
        report["status"],
        ms=max(report["duration_ms"], 0),
        failed_at=None if report["status"] == "passed" else case.lines.get(line),
        message=report["message"],
        stack=report["stack"],
        note=note,
        **evidence,
    )
    return outcome, stopped == "run"


def _watch(
    process: subprocess.Popen,
    paths: dict[str, Path],
    test_limit_s: float,
    run_deadline: float,
    wait: Callable[[], None],
) -> tuple[str | None, float | None]:
    """Wait for the subprocess. Returns (which limit it broke: "test", "run", "start", "teardown" or
    None, when its test body started)."""
    start_deadline = time.monotonic() + START_LIMIT_S
    body_started: float | None = None
    end_deadline: float | None = None
    while process.poll() is None:
        now = time.monotonic()
        if body_started is None and paths["started"].exists():
            body_started = now
        if end_deadline is None and paths["result.json"].exists():
            end_deadline = now + TEARDOWN_LIMIT_S
        if now > run_deadline:
            return "run", body_started
        if end_deadline is not None:
            if now > end_deadline:
                return "teardown", body_started
        elif body_started is not None:
            if now > body_started + test_limit_s:
                return "test", body_started
        elif now > start_deadline:
            return "start", body_started
        wait()
    return None, body_started


def _send(fd: int, data: bytes) -> None:
    """Write the login into a test's pipe; a test that ends without reading it breaks the pipe."""
    try:
        with os.fdopen(fd, "wb") as pipe:
            pipe.write(data)
    except OSError:
        pass


def _read_report(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _read_line(path: Path) -> int | None:
    try:
        return int(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _descendants(pid: int) -> list[int]:
    """Every process below `pid` (Linux): the browser starts its own process group."""
    children: dict[int, list[int]] = {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            parent = int(stat.read_text(encoding="utf-8", errors="replace").rpartition(")")[2].split()[1])
        except (OSError, IndexError, ValueError):
            continue
        children.setdefault(parent, []).append(int(stat.parent.name))
    found, queue = [], [pid]
    while queue:
        below = children.get(queue.pop(), [])
        found += below
        queue += below
    return found


def _kill_tree(process: subprocess.Popen) -> None:
    """Stop the test process and everything it started; harmless when it has already ended."""
    if os.name == "nt":
        if process.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False)
    else:
        below = _descendants(process.pid)  # read before killing: orphans change parent
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        for pid in below:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
    process.wait(timeout=30)
