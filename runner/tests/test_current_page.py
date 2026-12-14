"""Story 6.7: the browser is used by hand between jobs, and the page as shown is inspected.

The fixture page acts on a timer, standing in for the tester: nothing runs a job while it does.
"""

import time

from contracts import (
    AllowOriginsRequest,
    InspectionResult,
    InspectRequest,
    LocatorCheckResult,
    VerifyLocatorsRequest,
)

from tests.conftest import FixtureHandler

TIMEOUT_S = 60
SESSION = "ses_hand"


def load(worker, job_id, url, allowed) -> InspectionResult:
    return _run(worker, "inspect", InspectRequest(job_id=job_id, session_id=SESSION, url=url, allowed_origins=allowed))


def current(worker, job_id, allowed, session_id=SESSION) -> InspectionResult:
    request = InspectRequest(job_id=job_id, session_id=session_id, allowed_origins=allowed, current_page=True)
    return _run(worker, "current", request)


def _run(worker, kind, request) -> InspectionResult:
    _, future = worker.submit_inspect(kind, request)
    future.result(timeout=TIMEOUT_S)
    out = worker.settings.exchange_dir / "out" / request.job_id
    return InspectionResult.model_validate_json((out / "result.json").read_text())


def wait_for(condition, what):
    end = time.monotonic() + 20
    while not condition():
        assert time.monotonic() < end, f"timed out waiting for {what}"
        time.sleep(0.05)


def ids(result):
    return [f.attributes.get("id") for f in result.inspection.findings]


def test_form_submitted_while_idle_is_inspected_without_reload(worker, base_url):
    load(worker, "ins_form", base_url + "/byhand.html?do=submit", [base_url])
    FixtureHandler.hits.clear()

    wait_for(lambda: "/order" in FixtureHandler.hits, "the submit while no job runs")
    result = current(worker, "ins_after", [base_url])

    assert result.current_page is True
    assert result.inspection.status == "complete"
    assert result.inspection.final_url == result.inspection.requested_url == base_url + "/order"
    assert ids(result) == ["again"]
    assert FixtureHandler.hits.count("/order") == 1  # a reload would have asked again


def test_newest_tab_is_the_current_page(worker, base_url):
    load(worker, "ins_opener", base_url + "/byhand.html?do=popup", [base_url])
    FixtureHandler.hits.clear()

    wait_for(lambda: "/login.html" in FixtureHandler.hits, "the new tab")
    result = current(worker, "ins_tab", [base_url])

    assert result.inspection.final_url == base_url + "/login.html"


def test_blocked_navigation_is_offered_and_allowing_it_takes_effect(worker, servers):
    main, other = servers
    load(worker, "ins_leave", main + "/byhand.html?do=leave", [main])
    wait_for(lambda: worker.blocked_origins(SESSION) == [other], "the blocked origin")

    stuck = current(worker, "ins_stuck", [main])  # the tab shows the browser's error page
    assert stuck.inspection.status == "unreachable" and stuck.inspection.findings == []

    request = AllowOriginsRequest(session_id=SESSION, allowed_origins=[main, other])
    assert worker.submit_allow(request).result(timeout=TIMEOUT_S) is True
    assert worker.blocked_origins(SESSION) == []
    session = worker._contexts[SESSION]
    assert session.state.allowed == {main, other}

    # the same navigation again, this time from the running context
    load(worker, "ins_again", main + "/byhand.html?do=leave", [main, other])
    FixtureHandler.hits.clear()
    wait_for(lambda: "/login.html" in FixtureHandler.hits, "the navigation to the approved origin")
    assert current(worker, "ins_there", [main, other]).inspection.final_url == other + "/login.html"


def test_blocked_subresources_are_not_offered(worker, servers):
    main, _ = servers
    load(worker, "ins_sub", main + "/crossorigin.html", [main])
    assert worker.blocked_origins(SESSION) == []


def test_current_page_of_an_unapproved_origin_is_not_captured(worker, base_url):
    load(worker, "ins_ok", base_url + "/login.html", [base_url])
    result = current(worker, "ins_revoked", [])
    assert result.inspection.status == "unreachable" and result.inspection.findings == []
    assert result.inspection.final_url == base_url + "/login.html"
    assert not (worker.settings.exchange_dir / "out" / "ins_revoked" / "screenshot.png").exists()


def test_current_page_without_a_browser_page(worker):
    result = current(worker, "ins_none", [], session_id="ses_never")
    assert result.inspection.status == "unreachable" and "No page is open" in result.inspection.reason
    assert worker.session_ids() == []


def test_a_dialog_between_jobs_waits_for_the_tester_and_does_not_block_the_next_job(worker, base_url):
    load(worker, "ins_dialog", base_url + "/byhand.html?do=confirm", [base_url])
    FixtureHandler.hits.clear()
    wait_for(lambda: worker._dialogs, "the dialog")
    time.sleep(0.5)
    assert FixtureHandler.hits == []  # nobody answered it

    result = current(worker, "ins_dialog2", [base_url])
    assert result.inspection.final_url == base_url + "/byhand.html?do=confirm"
    assert worker._dialogs == []


# ---------------------------------------------------------------- locator check of the current page (Story 6.8)

AGAIN = {"member": "again_button", "strategy": "css", "args": {"selector": "#again"}}


def verify_current(worker, job_id, allowed, session_id=SESSION) -> LocatorCheckResult:
    request = VerifyLocatorsRequest(
        job_id=job_id, session_id=session_id, allowed_origins=allowed, locators=[AGAIN], current_page=True
    )
    _, future = worker.submit_inspect("verify", request)
    future.result(timeout=TIMEOUT_S)
    out = worker.settings.exchange_dir / "out" / job_id
    return LocatorCheckResult.model_validate_json((out / "result.json").read_text())


def test_current_page_is_counted_without_reload(worker, base_url):
    load(worker, "ins_form2", base_url + "/byhand.html?do=submit", [base_url])
    FixtureHandler.hits.clear()
    wait_for(lambda: "/order" in FixtureHandler.hits, "the submit while no job runs")

    result = verify_current(worker, "vfy_after", [base_url])

    assert result.status == "ok" and result.final_url == base_url + "/order"
    assert [(c.member, c.match_count) for c in result.counts] == [("again_button", 1)]
    assert FixtureHandler.hits.count("/order") == 1  # neither reloaded nor clicked


def test_locator_check_reads_the_newest_tab(worker, base_url):
    load(worker, "ins_opener2", base_url + "/byhand.html?do=popup", [base_url])
    FixtureHandler.hits.clear()
    wait_for(lambda: "/login.html" in FixtureHandler.hits, "the new tab")

    result = verify_current(worker, "vfy_tab", [base_url])

    assert result.status == "ok" and result.final_url == base_url + "/login.html"


def test_current_page_of_an_unapproved_origin_is_not_counted(worker, base_url):
    load(worker, "ins_ok2", base_url + "/login.html", [base_url])
    result = verify_current(worker, "vfy_revoked", [])
    assert result.status == "unreachable" and result.counts == []
    assert "not an approved origin" in result.reason


def test_locator_check_without_a_browser_page(worker):
    result = verify_current(worker, "vfy_none", [], session_id="ses_never")
    assert result.status == "unreachable" and "No page is open" in result.reason
    assert worker.session_ids() == []
