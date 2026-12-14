"""Test runs in a real browser (Story 7.1): each job's files are written as the backend writes them.

The test files stand in for rendered code; some do what generated code cannot (the backend's
allowlist forbids `os`) to provoke a crash.
"""

import hashlib
import json
import logging
import os
import zipfile
from pathlib import Path

import pytest
from contracts import InspectRequest, LoginCheckRequest, ManifestCase, RunManifest, RunResult, RunTestsRequest

from app import run_tests
from tests.conftest import SECRET, TOKEN

TIMEOUT_S = 180
PAGE = """from playwright.sync_api import Page


class LoginPage:
    def __init__(self, page: Page) -> None:
        self.page = page
"""


def job(worker, tests: dict[str, str], origins: list[str], job_id="run_t", tamper=None, login=None, **limits):
    """Write tests/{job_id}/ and its manifest. `tests` maps a test name to its body; `login` lists the
    code's origins when the run reuses the manual login."""
    source = ["from playwright.sync_api import Page, expect", "", "from pages.login_page import LoginPage"]
    cases, names = [], []
    for name, body in tests.items():
        source += ["", "", f"def {name}(page: Page) -> None:"]
        first = len(source) + 1
        source += [f"    {line}" for line in body.strip().split("\n")]
        lines = {n: f"line {n - first + 1} of {name}" for n in range(first, len(source) + 1)}
        names.append(name)
        cases.append(
            ManifestCase(tc_id=f"tc_{len(names)}", test_name=name, file="tests/test_login_page.py", lines=lines)
        )
    files = {"pages/login_page.py": PAGE, "tests/test_login_page.py": "\n".join(source) + "\n"}
    limits = {"test_timeout_ms": 30000, "run_timeout_ms": 120000, **limits}
    identity = {"code_id": "code_t", "version": 1, "content_sha256": "a" * 64}
    manifest = RunManifest(
        run_id=job_id,
        session_id="ses_t",
        files={p: hashlib.sha256(t.encode()).hexdigest() for p, t in files.items()},
        allowed_origins=origins,
        cases=cases,
        reuse_login=login is not None,
        login_origins=login or [],
        **identity,
        **limits,
    )
    folder = worker.settings.exchange_dir / "tests" / job_id
    payload = manifest.model_dump_json().encode()
    for path, data in {**{p: t.encode() for p, t in files.items()}, "manifest.json": payload}.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_bytes(data)
    if tamper:
        (folder / tamper).write_bytes((folder / tamper).read_bytes() + b"\n# changed\n")
    return RunTestsRequest(
        job_id=job_id,
        session_id="ses_t",
        manifest_sha256=hashlib.sha256(payload).hexdigest(),
        reuse_login=login is not None,
        **identity,
        **limits,
    )


def execute(worker, request) -> tuple[RunResult, Path]:
    _, future = worker.submit_inspect("run", request)
    future.result(timeout=TIMEOUT_S)
    out = worker.settings.exchange_dir / "out" / request.job_id
    assert (out / "DONE").exists()
    return RunResult.model_validate_json((out / "result.json").read_text()), out


def snapshot(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def evidence(case, out: Path) -> None:
    assert case.screenshot == f"cases/{case.tc_id}.png" and (out / case.screenshot).read_bytes()[:4] == b"\x89PNG"
    assert case.trace == f"cases/{case.tc_id}.zip" and zipfile.is_zipfile(out / case.trace)


def test_pass_and_wrong_expectation(worker, base_url):
    request = job(
        worker,
        {
            "test_right": f"""
page.goto("{base_url}/login.html")
expect(page).to_have_url("{base_url}/login.html")
""",
            "test_wrong": f"""
page.goto("{base_url}/login.html")
expect(page.locator("body"), "welcome").to_contain_text("No such text", timeout=500)
""",
        },
        [base_url],
    )
    written = snapshot(worker.settings.exchange_dir / "tests")
    result, out = execute(worker, request)
    assert (result.status, result.reason, result.run_id, result.code_id) == ("failed", None, "run_t", "code_t")
    right, wrong = result.cases
    assert (right.status, right.message, right.failed_at, right.note) == ("passed", None, None, None), right
    assert (wrong.status, wrong.failed_at) == ("failed", "line 2 of test_wrong"), wrong
    assert "welcome" in wrong.message and "test_login_page.py" in wrong.stack
    assert right.duration_ms > 0 and result.browser_ms >= right.duration_ms
    evidence(right, out)
    evidence(wrong, out)
    assert snapshot(worker.settings.exchange_dir / "tests") == written


def test_each_test_is_fresh_and_the_inspection_login_survives(worker, base_url):
    def inspect(kind, job_id, path):
        request = InspectRequest(job_id=job_id, session_id="ses_t", url=base_url + path, allowed_origins=[base_url])
        worker.submit_inspect(kind, request)[1].result(timeout=TIMEOUT_S)
        out = worker.settings.exchange_dir / "out" / job_id
        return [f["accessible_name"] for f in json.loads((out / "result.json").read_text())["inspection"]["findings"]]

    inspect("inspect", "ins_cookie", "/setcookie")  # stands in for a login by hand
    context = worker._contexts["ses_t"].context
    signed_out = f"""
page.goto("{base_url}/whoami")
expect(page.get_by_role("link", name="Please sign in")).to_be_visible()
page.goto("{base_url}/setcookie")
"""
    result, _ = execute(worker, job(worker, {"test_a": signed_out, "test_b": signed_out}, [base_url]))
    assert [c.status for c in result.cases] == ["passed", "passed"], result.cases
    assert worker._contexts["ses_t"].context is context
    assert inspect("reinspect", "ins_after", "/whoami") == ["Welcome back"]


def test_hung_and_crashed_tests_lose_only_themselves(worker, base_url):
    ok = f'page.goto("{base_url}/login.html")'
    tests = {
        "test_hung": f"{ok}\npage.wait_for_timeout(600000)",
        "test_crash": f"{ok}\nimport os\nos._exit(3)",
        "test_fine": ok,
    }
    result, out = execute(worker, job(worker, tests, [base_url], test_timeout_ms=6000))
    hung, crashed, fine = result.cases
    assert (hung.status, hung.failed_at) == ("timeout", "line 2 of test_hung"), hung
    assert "6000 ms" in hung.message and hung.screenshot is None and hung.trace is None
    assert "No screenshot or trace" in hung.note and hung.duration_ms >= 6000
    assert (crashed.status, crashed.failed_at) == ("error", "line 3 of test_crash"), crashed
    assert "exit code 3" in crashed.message and crashed.note
    assert fine.status == "passed", fine
    evidence(fine, out)
    assert result.status == "failed" and result.reason is None


def test_a_page_landing_on_an_unapproved_origin_fails(worker, servers):
    main, other = servers
    tests = {
        "test_redirect": f'page.goto("{main}/leave")\nexpect(page.get_by_role("button").first).to_be_visible()',
        "test_blocked": f'page.goto("{main}/login.html")\npage.evaluate("location.href = \'{other}/signin.html\'")\n'
        "page.wait_for_timeout(1000)",
    }
    result, _ = execute(worker, job(worker, tests, [main]))
    redirected, blocked = result.cases
    for case in (redirected, blocked):
        assert case.status == "failed" and f"{other}, which is not an approved origin" in case.message, case
        assert case.failed_at


def test_a_tampered_job_runs_nothing(worker, base_url):
    for i, path in enumerate(("tests/test_login_page.py", "pages/login_page.py", "manifest.json")):
        request = job(worker, {"test_a": f'page.goto("{base_url}/never")'}, [base_url], f"run_x{i}", tamper=path)
        result, out = execute(worker, request)
        assert result.status == "failed" and result.cases == [] and "ran nothing" in result.reason
        assert not list(out.glob("cases/*"))


def test_unsafe_paths_are_refused(worker, tmp_path):
    request = job(worker, {"test_a": "pass"}, [])
    folder = worker.settings.exchange_dir / "tests" / request.job_id
    manifest = json.loads((folder / "manifest.json").read_text())
    manifest["files"] = {"../escape.py": "0" * 64}
    payload = json.dumps(manifest).encode()
    (folder / "manifest.json").write_bytes(payload)
    request.manifest_sha256 = hashlib.sha256(payload).hexdigest()
    try:
        run_tests.load_job(worker.settings.exchange_dir, request)
    except run_tests.Refused as error:
        assert "not a test file" in str(error)
    else:
        raise AssertionError("not refused")


def test_the_run_limit_stops_the_run_and_lists_every_test(worker, base_url):
    hang = f'page.goto("{base_url}/login.html")\npage.wait_for_timeout(600000)'
    request = job(worker, {"test_a": hang, "test_b": hang}, [base_url], run_timeout_ms=8000)
    result, _ = execute(worker, request)
    assert result.status == "failed" and "time limit of 8000 ms" in result.reason
    assert [c.status for c in result.cases] == ["timeout", "timeout"]
    assert result.cases[1].note == "Not run."


def test_run_api(tmp_path, monkeypatch, base_url):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("EXCHANGE_DIR", str(tmp_path / "exchange"))
    from app.api import app

    with TestClient(app) as client:
        worker = app.state.worker
        request = job(worker, {"test_a": f'page.goto("{base_url}/login.html")'}, [base_url], "run_api")
        response = client.post("/run_tests", json=request.model_dump(mode="json"))
        assert response.json() == {"job_id": "run_api", "queue_position": 0}
        assert client.get("/runs/run_api").json() == {"job_id": "run_api", "active": True}
        assert client.post("/run_tests", json=request.model_dump(mode="json")).status_code == 409
        events = []
        with client.stream("GET", "/events", params={"job_id": "run_api"}) as stream:
            for line in stream.iter_lines():
                if line.startswith("data:"):
                    events.append(json.loads(line[5:]))
                    if events[-1]["event"] == "job_done":
                        break
        assert events[-1]["data"]["result_kind"] == "run"
        assert [e["data"]["total"] for e in events if e["step"] == "test"] == [1]
        worker.submit_close("ses_none").result(timeout=TIMEOUT_S)  # the queue is past the run
        assert client.get("/runs/run_api").json()["active"] is False


# ---------------------------------------------------------------- reusing the manual login (Story 7.2)

linux = pytest.mark.skipif(os.name == "nt", reason="the login is handed over through an inherited pipe")


def browse(worker, url: str, job_id: str, origins: list[str]) -> None:
    """Open a page in the Session's inspection browser, as the tester would."""
    request = InspectRequest(job_id=job_id, session_id="ses_t", url=url, allowed_origins=origins)
    worker.submit_inspect("reinspect", request)[1].result(timeout=TIMEOUT_S)


def has_login(worker, origins: list[str], session_id="ses_t") -> bool:
    request = LoginCheckRequest(session_id=session_id, origins=origins)
    return worker.submit_has_login(request).result(timeout=TIMEOUT_S)


def signed_in(base_url: str) -> str:
    """A test body that only passes signed in, then signs out."""
    return f"""
page.goto("{base_url}/private")
expect(page.get_by_role("button", name="Your account")).to_be_visible(timeout=2000)
assert page.evaluate("localStorage.getItem('token').length") == {len(TOKEN)}
page.context.clear_cookies()
page.evaluate("localStorage.clear()")
"""


@linux
def test_reused_login_signs_every_test_in_and_keeps_no_trace(worker, base_url):
    browse(worker, f"{base_url}/signin?big", "ins_login", [base_url])
    browse(worker, f"{base_url}/login.html", "ins_elsewhere", [base_url])
    assert has_login(worker, [base_url])
    body = signed_in(base_url) + "assert page.evaluate('localStorage.length') == 0"
    check_big = signed_in(base_url).replace("getItem('token').length", "getItem('big').length")
    check_big = check_big.replace(f"== {len(TOKEN)}", "== 300000")
    request = job(worker, {"test_a": body, "test_b": body, "test_c": check_big}, [base_url], login=[base_url])
    result, out = execute(worker, request)

    assert result.login_reused and result.status == "passed", result
    for case in result.cases:
        assert case.trace is None and case.note == run_tests.NO_TRACE_NOTE
        assert (out / case.screenshot).read_bytes()[:4] == b"\x89PNG"
    assert not list(out.rglob("*.zip"))
    browse(worker, f"{base_url}/private", "ins_after", [base_url])  # only read, though every test signed out
    after = json.loads((worker.settings.exchange_dir / "out" / "ins_after" / "result.json").read_text())
    assert [f["accessible_name"] for f in after["inspection"]["findings"]] == ["Your account"]


def test_without_the_opt_in_tests_start_signed_out(worker, base_url):
    browse(worker, f"{base_url}/signin", "ins_login", [base_url])
    body = f"""
page.goto("{base_url}/private")
expect(page.get_by_role("link", name="Please sign in")).to_be_visible()
assert page.evaluate("localStorage.length") == 0
"""
    result, out = execute(worker, job(worker, {"test_a": body}, [base_url]))
    (case,) = result.cases
    assert case.status == "passed" and not result.login_reused, case
    assert "login_reused" not in (out / "result.json").read_text()
    evidence(case, out)


@linux
def test_the_login_is_in_no_file_log_argument_environment_or_result(worker, base_url, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    browse(worker, f"{base_url}/signin", "ins_login", [base_url])
    # spelled in pieces, so the test file does not hold the values itself
    search = f"""
import tempfile
from pathlib import Path
page.goto("{base_url}/private")
expect(page.get_by_role("button", name="Your account")).to_be_visible()
secrets = [("sup3r-" + "s3cret-" + tail).encode() for tail in ("session-value", "stored-token")]
run_dir = Path(tempfile.gettempdir()).parents[1]
seen = [p for p in run_dir.rglob("*") if p.is_file()]
seen += [Path("/proc/self/environ"), Path("/proc/self/cmdline")]
assert len(seen) > 5
for path in seen:
    data = path.read_bytes() if path.exists() else b""
    assert not any(s in data for s in secrets), str(path)
"""
    leak = f"""
page.goto("{base_url}/login.html")
raise AssertionError("token is " + page.evaluate("localStorage.getItem('token')"))
"""
    quote = f"""
page.goto("{base_url}/login.html")
page.evaluate("document.body.textContent = localStorage.getItem('token')")
expect(page.locator("body")).to_have_text("nothing", timeout=500)
"""
    crash = f"""
import sys
page.goto("{base_url}/login.html")
print(page.evaluate("localStorage.getItem('token')"), file=sys.__stderr__, flush=True)
import os
os._exit(3)
"""
    tests = {"test_search": search, "test_leak": leak, "test_quote": quote, "test_crash": crash}
    result, out = execute(worker, job(worker, tests, [base_url], login=[base_url]))

    searched, leaked, quoted, crashed = result.cases
    assert searched.status == "passed", searched
    assert leaked.status == "failed" and "token is [hidden]" in leaked.message and leaked.stack
    assert quoted.status == "failed" and "[hidden]" in quoted.message
    assert crashed.status == "error" and crashed.stack is None and run_tests.NO_TRACE_NOTE in crashed.note
    files = snapshot(worker.settings.exchange_dir)
    assert files
    output = capfd.readouterr()
    logged = [caplog.text, output.out, output.err, result.model_dump_json()]
    for secret in (SECRET, TOKEN):
        assert not [name for name, data in files.items() if secret.encode() in data]
        assert not any(secret in text for text in logged)


@linux
def test_a_login_that_is_gone_runs_nothing(worker, base_url):
    browse(worker, f"{base_url}/signin", "ins_login", [base_url])
    request = job(worker, {"test_a": signed_in(base_url)}, [base_url], login=[base_url])
    worker.submit_close("ses_t").result(timeout=TIMEOUT_S)
    result, out = execute(worker, request)
    assert result.status == "failed" and result.cases == [] and not result.login_reused
    assert "sign in by hand in the browser first" in result.reason
    assert not list(out.glob("cases/*"))


def test_has_login_needs_something_stored_for_the_codes_origins(worker, servers):
    main = servers[0]
    other = servers[1].replace("127.0.0.1", "localhost")  # another site, not only another port
    assert not has_login(worker, [main])  # no inspection browser
    browse(worker, f"{main}/login.html", "ins_plain", [main])
    assert not has_login(worker, [main])  # nothing stored
    browse(worker, f"{other}/signin", "ins_other", [main, other])
    assert not has_login(worker, [main]) and has_login(worker, [other])
    assert not has_login(worker, [other], session_id="ses_other")


def test_only_approved_origins_are_copied():
    def cookie(domain):
        return {"name": domain, "domain": domain}

    def storage(origin, items=(("k", "v"),)):
        return {"origin": origin, "localStorage": [{"name": n, "value": v} for n, v in items]}

    domains = ["app.test", ".app.test", ".shop.app.test", "api.app.test", "ads.test", ".ads.test", "xapp.test"]
    state = {
        "cookies": [cookie(d) for d in domains],
        "origins": [storage("https://app.test"), storage("http://app.test"), storage("https://ads.test")],
    }
    copied = run_tests.login_for(state, ["https://app.test"], ["https://app.test"])
    assert [c["domain"] for c in copied["cookies"]] == ["app.test", ".app.test"]
    assert [o["origin"] for o in copied["origins"]] == ["https://app.test"]
    below = run_tests.login_for(state, ["https://shop.app.test"], ["https://shop.app.test"])
    assert [c["domain"] for c in below["cookies"]] == [".app.test", ".shop.app.test"]
    # approved, but not opened by the code: copied only alongside a login for the code's own origins
    assert run_tests.login_for(state, ["https://app.test", "https://none.test"], ["https://none.test"]) is None
    assert run_tests.login_for(None, ["https://app.test"], ["https://app.test"]) is None
    empty = {"cookies": [], "origins": [storage("https://app.test", ())]}
    assert run_tests.login_for(empty, ["https://app.test"], ["https://app.test"]) is None
