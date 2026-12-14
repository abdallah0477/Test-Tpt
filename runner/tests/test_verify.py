"""Locator checks (Story 6.4): counts, failure states, allowlist, the session's cookies, DONE last."""

import json
import socket

from contracts import InspectRequest, LocatorCheckResult, VerifyLocatorsRequest

TIMEOUT_S = 60

SUBMIT = {"member": "submit_button", "strategy": "role", "args": {"role": "button", "name": "Submit", "exact": True}}
EMAIL = {"member": "email_input", "strategy": "label", "args": {"text": "Email address", "exact": True}}
MISSING = {"member": "gone_element", "strategy": "test_id", "args": {"test_id": "nope"}}
BROKEN = {"member": "broken_element", "strategy": "css", "args": {"selector": "[["}}
WELCOME = {"member": "welcome_button", "strategy": "role", "args": {"role": "button", "name": "Welcome back"}}


def verify(worker, url, origins, locators, job_id, session_id="ses_v", **fields):
    request = VerifyLocatorsRequest(
        job_id=job_id, session_id=session_id, url=url, allowed_origins=origins, locators=locators, **fields
    )
    _, future = worker.submit_inspect("verify", request)
    future.result(timeout=TIMEOUT_S)
    out = worker.settings.exchange_dir / "out" / job_id
    return LocatorCheckResult.model_validate_json((out / "result.json").read_text()), out


def counts(result) -> dict[str, int]:
    return {c.member: c.match_count for c in result.counts}


def test_unique_duplicate_missing_and_selector_error(worker, base_url):
    url = base_url + "/duplicates.html"
    result, out = verify(worker, url, [base_url], [EMAIL, SUBMIT, MISSING, BROKEN], "vfy_counts")
    assert result.status == "ok" and result.reason is None
    assert (result.job_id, result.session_id, result.final_url) == ("vfy_counts", "ses_v", url)
    assert counts(result) == {"email_input": 1, "submit_button": 2, "gone_element": 0, "broken_element": 0}
    files = {p.name: p.stat().st_mtime_ns for p in out.iterdir()}
    assert set(files) == {"result.json", "DONE"} and files["DONE"] >= files["result.json"]
    events = worker.bus.history("vfy_counts")
    assert events[0].event == "job_queued" and events[-1].event == "job_done"
    assert events[-1].data.result_kind == "locator_check"
    assert {e.step for e in events if e.event == "job_progress"} == {"load", "locators"}


def test_no_members_still_loads_the_page(worker, base_url):
    result, _ = verify(worker, base_url + "/duplicates.html", [base_url], [], "vfy_empty")
    assert result.status == "ok" and result.counts == []
    assert result.final_url == base_url + "/duplicates.html"


def test_unreachable(worker):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{s.getsockname()[1]}/"
    result, out = verify(worker, url, [url], [EMAIL], "vfy_refused")
    assert result.status == "unreachable" and "ERR_CONNECTION_REFUSED" in result.reason
    assert result.counts == [] and result.final_url is None
    assert (out / "DONE").exists()


def test_load_timeout(worker, base_url):
    result, _ = verify(worker, base_url + "/slow", [base_url], [EMAIL], "vfy_slow", load_timeout_ms=1000)
    assert result.status == "timeout" and "1000 ms" in result.reason and result.counts == []


def test_redirect_reports_the_final_url(worker, base_url):
    result, _ = verify(worker, base_url + "/account", [base_url], [SUBMIT], "vfy_redirect")
    assert result.status == "ok"
    assert result.final_url == base_url + "/signin.html"
    assert counts(result) == {"submit_button": 0}


def test_unapproved_origin_is_blocked(worker, servers):
    main, other = servers
    result, _ = verify(worker, other + "/duplicates.html", [main], [EMAIL], "vfy_blocked")
    assert result.status == "unreachable" and "not an approved origin" in result.reason
    assert worker._contexts["ses_v"].state.blocked == [other]


def test_counts_in_the_logged_in_inspection_context(worker, base_url):
    # Stand-in for the tester signing in by hand: an inspection leaves a cookie in the context.
    request = InspectRequest(
        job_id="ins_login", session_id="ses_in", url=base_url + "/setcookie", allowed_origins=[base_url]
    )
    worker.submit_inspect("inspect", request)[1].result(timeout=TIMEOUT_S)
    context = worker._contexts["ses_in"].context

    url = base_url + "/whoami"
    result, _ = verify(worker, url, [base_url], [WELCOME], "vfy_in", session_id="ses_in")
    assert counts(result) == {"welcome_button": 1}
    assert worker._contexts["ses_in"].context is context
    other, _ = verify(worker, url, [base_url], [WELCOME], "vfy_out", session_id="ses_out")
    assert counts(other) == {"welcome_button": 0}


def test_crash_still_writes_result_and_done(worker, base_url, monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr("app.worker.verify_page", boom)
    result, out = verify(worker, base_url + "/duplicates.html", [base_url], [EMAIL], "vfy_crash")
    assert result.status == "runner_error" and "RuntimeError" in result.reason
    assert (out / "DONE").exists()
    assert json.loads((out / "result.json").read_text())["counts"] == []
    assert worker.bus.history("vfy_crash")[-1].event == "job_failed"
