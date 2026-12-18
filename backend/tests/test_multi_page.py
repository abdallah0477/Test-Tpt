"""Story 6.7: inspect the current page, approve blocked origins, keep a page list and plan across it."""

import json

import httpx
import pytest
from contracts import InspectionResult, InspectionStatus, Session, TestPlanContent, content_sha256
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app
from app.utils import gates, runner_client, store
from app.utils.config import get_config
from app.v1.inspection import jobs
from tests.samples import sample_inspection
from tests.test_assistant import Ses
from tests.test_inspection import FakeRunner
from tests.test_test_design import GOAL, answer, approve, edit, fref, plan_question, run_clarify, run_plan
from tests.test_test_design import fake as fake  # noqa: PLC0414 - fixture

PAGE_URL = "http://localhost:5000/login"
PAGE1 = "ins_01JD0000000000000000000011"
PAGE2 = "ins_01JD0000000000000000000012"
SECOND_URL = "http://localhost:5000/account"


@pytest.fixture
def client(fake):
    with TestClient(app) as c:
        yield c


def p1(finding_id):
    return {"inspection_id": PAGE1, "finding_id": finding_id}


def p2(finding_id):
    return {"inspection_id": PAGE2, "finding_id": finding_id}


def store_page(session_id, inspection_id, url, findings=None):
    inspection = sample_inspection(inspection_id, session_id)
    inspection.requested_url = inspection.final_url = url
    if findings is not None:
        inspection.findings = findings
    store.write_once(f"inspections/{inspection_id}/inspection.json", inspection)
    return inspection


def two_page_session(client, refs1=("f_001", "f_002"), refs2=("f_001", "f_002")) -> Ses:
    s = Ses(client)
    store_page(s.id, PAGE1, PAGE_URL)
    store_page(s.id, PAGE2, SECOND_URL)
    s.put("goal", {"text": GOAL})
    for inspection_id, ref, refs in ((PAGE1, p1, refs1), (PAGE2, p2, refs2)):
        s.post("pages", {"inspection_id": inspection_id, "refs": [ref(i) for i in refs]})
    return s


def two_page_case(**overrides):
    """Sign in on page 1 (f_002), then act on page 2's button (the model sees it as f_1002)."""
    case = {
        "title": "Continue after signing in",
        "text": "The account page can be used after signing in.",
        "refs": ["f_002", "f_1002"],
        "preconditions": [],
        "steps": [
            {"action": "click", "finding_id": "f_002"},
            {"action": "fill", "finding_id": "f_1003", "value": "a@b.c"},
            {"action": "click", "finding_id": "f_1002"},
        ],
        "expected": [{"description": "the button", "finding_id": "f_1002", "check": "visible"}],
    }
    return case | overrides


def plan_two_pages(client, fake, **overrides) -> tuple[Ses, str]:
    s = two_page_session(client, refs2=("f_001", "f_002", "f_003"))
    fake.contents = [answer(two_page_case(**overrides))]
    done = run_plan(client, s.id)[-1]
    assert done.event == "job_done", done
    return s, done.data.result_id


def current(s: Ses) -> dict:
    return s.client.get(f"/api/v1/session/{s.id}").json()


def plan_of(client, tp_id):
    return client.get(f"/api/v1/test_design/plans/{tp_id}").json()


# ---------------------------------------------------------------- page list


def test_pages_are_ordered_and_re_adding_replaces(client):
    s = two_page_session(client)
    s.post("pages", {"inspection_id": PAGE1, "refs": [p1("f_003")]})
    pages = current(s)["pages"]
    assert [p["inspection_id"] for p in pages] == [PAGE1, PAGE2]
    assert [r["finding_id"] for r in pages[0]["refs"]] == ["f_003"]

    r = client.delete(f"/api/v1/session/{s.id}/pages/{PAGE1}", headers={"If-Match": str(current(s)["rev"])})
    assert r.status_code == 200 and [p["inspection_id"] for p in r.json()["pages"]] == [PAGE2]
    r = client.delete(f"/api/v1/session/{s.id}/pages/{PAGE1}", headers={"If-Match": str(current(s)["rev"])})
    assert r.status_code == 404


def test_page_needs_recorded_findings_and_a_rev(client):
    s = two_page_session(client)
    url = f"/api/v1/session/{s.id}/pages"
    head = {"If-Match": str(current(s)["rev"])}
    for body in ({"inspection_id": PAGE1, "refs": []}, {"inspection_id": PAGE1, "refs": [p2("f_001")]}):
        assert client.post(url, json=body, headers=head).status_code == 422
    assert client.post(url, json={"inspection_id": PAGE1, "refs": [p1("f_001")]}).status_code == 428


def test_session_stored_before_6_7_loads_without_pages():
    old = {"session_id": "ses_x", "scope": {"inspection_id": PAGE1, "refs": [p1("f_001")]}}
    assert Session.model_validate(old).pages == []


# ---------------------------------------------------------------- draft, edit, approve


def test_two_page_plan_acts_on_both_and_g1_works(client, fake):
    s, tp_id = plan_two_pages(client, fake)
    system, user = fake.messages[0][0]["content"], fake.messages[0][1]["content"]
    assert "several pages" in system
    findings = json.loads(user.split('<data name="findings">\n')[1].split("\n</data>")[0])
    assert [(f["finding_id"], f["page"]) for f in findings] == [
        ("f_001", 1), ("f_002", 1), ("f_1001", 2), ("f_1002", 2), ("f_1003", 2),
    ]  # fmt: skip
    pages = json.loads(user.split('<data name="pages">\n')[1].split("\n</data>")[0])
    assert pages == [{"page": 1, "url": PAGE_URL}, {"page": 2, "url": SECOND_URL}]

    stored = plan_of(client, tp_id)
    content = stored["content"]
    assert (content["inspection_id"], content["more_inspection_ids"]) == (PAGE1, [PAGE2])
    assert [step["target"] for step in content["cases"][0]["steps"]] == [p1("f_002"), p2("f_003"), p2("f_002")]
    assert [d["id"] for d in stored["derived_from"]] == [PAGE1, PAGE2]
    listed = client.get("/api/v1/test_design/plans", params={"session_id": s.id}).json()
    assert listed[0]["more_inspection_ids"] == [PAGE2]

    case = content["cases"][0]  # page 2's f_002 is a hidden button, so "visible" needs the tester
    confirmed = [{**case["expected"][0], "basis": "tester_confirmed"}]
    r = edit(client, tp_id, [{**case, "title": "Edited", "expected": confirmed}])
    assert r.status_code == 200, r.text
    assert r.json()["content"]["more_inspection_ids"] == [PAGE2]
    assert [d["id"] for d in r.json()["derived_from"][1:]] == [PAGE1, PAGE2]
    r = approve(client, tp_id, 2, r.json()["content_sha256"])
    assert r.status_code == 200, r.text
    assert plan_of(client, tp_id)["approved"] is True


def test_targets_outside_a_pages_scope_and_later_page_preconditions_are_retried(client, fake):
    s = two_page_session(client)  # page 2's email field (f_1003) is not in its Scope
    later_precondition = two_page_case(
        steps=[{"action": "click", "finding_id": "f_002"}],
        preconditions=[{"description": "x", "finding_id": "f_1002", "check": "visible"}],
    )
    fake.contents = [answer(two_page_case()), answer(later_precondition), answer(two_page_case(steps=[
        {"action": "click", "finding_id": "f_002"}, {"action": "click", "finding_id": "f_1002"}]))]  # fmt: skip
    done = run_plan(client, s.id)[-1]
    assert done.event == "job_done", done
    first, second = fake.messages[1][-1]["content"], fake.messages[2][-1]["content"]
    assert "f_1003 is not in the Scope" in first and "start page" in second


def test_a_later_page_needs_the_steps_that_lead_to_it(client, fake):
    """Every test starts on page 1: acting on page 2 first, or checking page 2 with no step on page 1, is retried."""
    s = two_page_session(client)
    page2_first = two_page_case(steps=[{"action": "click", "finding_id": "f_1002"}])
    no_step_on_page1 = two_page_case(steps=[{"action": "click", "finding_id": "f_1001"}])
    good = two_page_case(
        steps=[{"action": "click", "finding_id": "f_002"}, {"action": "click", "finding_id": "f_1002"}]
    )
    fake.contents = [answer(page2_first), answer(no_step_on_page1), answer(good)]
    done = run_plan(client, s.id)[-1]
    assert done.event == "job_done", done
    first, second = fake.messages[1][-1]["content"], fake.messages[2][-1]["content"]
    assert "steps[0]" in first and "test starts on page 1" in first and "page 1 that lead to page 2" in first
    assert "steps[0]" in second and "test starts on page 1" in second


def test_an_element_of_the_page_a_step_left_is_not_checked_after_it(client, fake):
    """One case shows that clicking f_002 opens page 2; another that ends with that click can't check page 1."""
    s = two_page_session(client)
    leads = two_page_case(
        steps=[{"action": "click", "finding_id": "f_002"}, {"action": "click", "finding_id": "f_1002"}]
    )
    on_page1 = {"description": "the form", "finding_id": "f_001", "check": "visible"}
    stays = two_page_case(title="Sign in", steps=[{"action": "click", "finding_id": "f_002"}], expected=[on_page1])
    moved = two_page_case(title="Sign in", steps=[{"action": "click", "finding_id": "f_002"}])
    fake.contents = [answer(leads, stays), answer(leads, moved)]
    done = run_plan(client, s.id)[-1]
    assert done.event == "job_done", done
    retry = fake.messages[1][-1]["content"]
    assert "the last step (click f_002) leads to page 2" in retry and "element of page 1 is gone" in retry


def test_a_start_page_check_after_leaving_it_becomes_a_precondition(client, fake):
    """'The help link is visible' after signing in is the same test checked before the first step."""
    s = two_page_session(client)
    on_page1 = {"description": "the help link is offered", "finding_id": "f_001", "check": "visible"}
    on_page2 = {"description": "the button", "finding_id": "f_1002", "check": "visible"}
    leads = two_page_case(
        steps=[{"action": "click", "finding_id": "f_002"}, {"action": "click", "finding_id": "f_1002"}]
    )
    signs_in = two_page_case(
        title="Sign in", steps=[{"action": "click", "finding_id": "f_002"}], expected=[on_page1, on_page2]
    )
    fake.contents = [answer(leads, signs_in)]
    done = run_plan(client, s.id)[-1]
    assert done.event == "job_done", done
    assert len(fake.messages) == 1  # no retry
    case = plan_of(client, done.data.result_id)["content"]["cases"][1]
    assert [(p["target"], p["check"]) for p in case["preconditions"]] == [(p1("f_001"), "visible")]
    assert [e["target"] for e in case["expected"]] == [p2("f_002")]


def test_an_address_check_tells_which_page_the_test_ends_on(client, fake):
    """Ending on /login (page 1) by the case's own address check, page 2's elements are gone."""
    s = two_page_session(client)
    steps = [{"action": "click", "finding_id": "f_002"}, {"action": "click", "finding_id": "f_1002"}]
    back = {"description": "back on the login page", "finding_id": None, "check": "url_contains", "value": "/login"}
    stale = {"description": "the page 2 link", "finding_id": "f_1001", "check": "visible"}
    fake.contents = [
        answer(two_page_case(steps=steps, expected=[back, stale])),
        answer(two_page_case(steps=steps, expected=[back])),
    ]
    done = run_plan(client, s.id)[-1]
    assert done.event == "job_done", done
    assert "the address check '/login' says the test ends on page 1" in fake.messages[1][-1]["content"]


def test_a_link_to_a_plan_page_tells_where_clicking_it_ends(client, fake):
    """Page 2's "Log out" link has href "login" (page 1): after clicking it, page 2's link is gone."""
    s = Ses(client)
    store_page(s.id, PAGE1, PAGE_URL)
    selector = 'a[href="login"]'
    link = {
        "finding_id": "f_004", "tag": "a", "role": "link", "accessible_name": "Log out", "visibility": "visible",
        "fingerprint": {"tag": "a", "role": "link", "accessible_name": "Log out"},
        "locators": [{"strategy": "css", "args": {"selector": selector}, "expr": f"page.locator('{selector}')",
                      "match_count": 1, "rank": 1, "reliability": "Medium"}],
    }  # fmt: skip
    findings = sample_inspection(PAGE2, s.id).findings
    store_page(s.id, PAGE2, SECOND_URL, findings=[*findings, type(findings[0]).model_validate(link)])
    s.put("goal", {"text": GOAL})
    s.post("pages", {"inspection_id": PAGE1, "refs": [p1("f_001"), p1("f_002")]})
    s.post("pages", {"inspection_id": PAGE2, "refs": [p2("f_001"), p2("f_004")]})
    steps = [{"action": "click", "finding_id": "f_002"}, {"action": "click", "finding_id": "f_1004"}]
    stale = {"description": "the link", "finding_id": "f_1004", "check": "visible"}
    back = {"description": "the form", "finding_id": "f_001", "check": "visible"}
    fake.contents = [
        answer(two_page_case(refs=["f_002", "f_1004"], steps=steps, expected=[stale])),
        answer(two_page_case(refs=["f_002", "f_1004"], steps=steps, expected=[back])),
    ]
    done = run_plan(client, s.id)[-1]
    assert done.event == "job_done", done
    assert "the last step (click f_1004) leads to page 1" in fake.messages[1][-1]["content"]


def test_a_stored_plan_tells_a_revision_where_a_step_leads(client, fake):
    from contracts import Inspection

    from app.utils.agent_loop import LoopScope
    from app.v1.test_design.plan import Navigation

    _, tp_id = plan_two_pages(client, fake)  # click f_002 (page 1), then act on page 2
    content = TestPlanContent.model_validate(plan_of(client, tp_id)["content"])
    first, second = (
        Inspection.model_validate(store.read_json(f"inspections/{i}/inspection.json")) for i in (PAGE1, PAGE2)
    )
    scope = LoopScope(first, refs=[fref("f_002", PAGE1)], more=[LoopScope(second, refs=[fref("f_002", PAGE2)])])
    assert Navigation.of([], scope, content.cases).moves == {"f_002": 2}


def test_an_address_is_checked_with_url_contains(client, fake):
    s = two_page_session(client)
    by_text = {"description": "the account page", "finding_id": None, "check": "text_contains", "value": "account.html"}
    by_url = {**by_text, "check": "url_contains"}
    steps = [{"action": "click", "finding_id": "f_002"}]
    fake.contents = [
        answer(two_page_case(steps=steps, expected=[by_text])),
        answer(two_page_case(steps=steps, expected=[by_url])),
    ]
    done = run_plan(client, s.id)[-1]
    assert done.event == "job_done", done
    assert "'account.html' is a page address" in fake.messages[1][-1]["content"]


def test_edit_checks_each_finding_against_its_own_page(client, fake):
    _, tp_id = plan_two_pages(client, fake)
    case = plan_of(client, tp_id)["content"]["cases"][0]
    bad_fit = {**case, "steps": [{"action": "fill", "target": p2("f_002"), "value": "x"}]}  # a button
    later = {**case, "preconditions": [{"target": p2("f_002"), "check": "visible"}]}
    foreign = {**case, "steps": [{"action": "click", "target": fref("f_001", "ins_01JD0000000000000000000009")
                                  .model_dump()}]}  # fmt: skip
    for bad, expected in ((bad_fit, "fill needs"), (later, "start page"), (foreign, "another Inspection")):
        r = edit(client, tp_id, [bad])
        assert r.status_code == 422 and expected in r.text, r.text


def test_same_finding_id_on_two_pages_is_not_a_contradiction(client, fake):
    """A precondition on page 1's f_003 and a fill of page 2's f_003 are different fields."""
    _, tp_id = plan_two_pages(client, fake)
    case = plan_of(client, tp_id)["content"]["cases"][0]
    check = {"target": p1("f_003"), "check": "value_equals", "value": "a@b.c", "basis": "tester_confirmed"}
    assert edit(client, tp_id, [{**case, "preconditions": [check]}]).status_code == 200


def test_contract_keeps_preconditions_on_the_start_page():
    content = {
        "inspection_id": PAGE1,
        "more_inspection_ids": [PAGE2],
        "cases": [
            {
                "tc_id": "tc_1",
                "title": "t",
                "preconditions": [{"target": p2("f_001"), "check": "visible"}],
                "steps": [{"action": "click", "target": p2("f_002")}],
                "expected": [{"target": p2("f_002"), "check": "visible"}],
            }
        ],
    }
    with pytest.raises(ValidationError, match="start page"):
        TestPlanContent.model_validate(content)


def test_clarify_sends_the_plans_scopes_and_names_the_page(client, fake):
    s, tp_id = plan_two_pages(client, fake, expected=[
        {"description": "a welcome message", "finding_id": None, "check": "visible"}])  # fmt: skip
    client.delete(f"/api/v1/session/{s.id}/pages/{PAGE2}", headers={"If-Match": str(current(s)["rev"])})
    fake.messages.clear()
    fake.contents = [plan_question("Is f_1002 followed by a welcome message?")]
    done = run_clarify(client, tp_id)[-1]
    assert done.event == "job_done", done
    user = fake.messages[0][1]["content"]
    findings = json.loads(user.split('<data name="findings">\n')[1].split("\n</data>")[0])
    # page 2 left the list: only what the plan targets remains of it; page 1 keeps its Scope
    assert [f["finding_id"] for f in findings] == ["f_001", "f_002", "f_1003", "f_1002"]  # targets in step order
    turn = client.post(f"/api/v1/test_design/plans/{tp_id}/clarification", json={"response_id": done.data.result_id})
    assert turn.json()["question"] == "Is f_002 (page 2) followed by a welcome message?"
    r = client.post(
        f"/api/v1/test_design/plans/{tp_id}/clarification/{turn.json()['clr_id']}/answer", json={"text": "Welcome"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["content"]["more_inspection_ids"] == [PAGE2]


# ---------------------------------------------------------------- budget


def test_too_many_findings_refuses_draft_and_clarify_without_a_job(client, fake, monkeypatch):
    s, tp_id = plan_two_pages(client, fake)
    template = sample_inspection(PAGE1, s.id).findings[0]
    big = [
        template.model_copy(update={"finding_id": f"f_{i:03d}", "accessible_name": "x" * 200}) for i in range(1, 101)
    ]
    store_page(s.id, "ins_01JD0000000000000000000003", SECOND_URL, big)
    s.post("pages", {"inspection_id": "ins_01JD0000000000000000000003",
                      "refs": [{"inspection_id": "ins_01JD0000000000000000000003", "finding_id": f.finding_id}
                               for f in big]})  # fmt: skip
    calls = len(fake.messages)
    r = client.post("/api/v1/test_design/plans", json={"session_id": s.id})
    error = r.json()["error"]
    assert r.status_code == 409 and error["code"] == "findings_over_budget", r.text
    assert error["details"]["omitted"] > 0 and f"{error['details']['omitted']} of 105" in error["message"]
    assert len(fake.messages) == calls

    monkeypatch.setenv("TPT__MODELS__ASSISTANT__NUM_PREDICT", "100000")
    get_config.cache_clear()
    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarify")
    assert r.status_code == 409 and r.json()["error"]["code"] == "findings_over_budget", r.text


# ---------------------------------------------------------------- stored plans


def test_one_page_plan_keeps_its_stored_shape_and_hash(client, fake):
    s = Ses(client)
    store_page(s.id, PAGE1, PAGE_URL)
    old = {
        "inspection_id": PAGE1,
        "goal": GOAL,
        "cases": [
            {
                "tc_id": "tc_1",
                "title": "t",
                "purpose": "",
                "preconditions": [],
                "steps": [{"action": "click", "target": p1("f_001"), "value": None}],
                "expected": [
                    {
                        "target": p1("f_001"),
                        "description": None,
                        "check": "visible",
                        "attribute": None,
                        "value": None,
                        "basis": "observed",
                    }
                ],  # fmt: skip
            }
        ],
    }
    assert TestPlanContent.model_validate(old).model_dump(mode="json") == old
    envelope = store.append_version("test_plan", "tp_01JD0000000000000000000001", old, session_id=s.id,
                                    created_by="assistant")  # fmt: skip
    assert envelope.content_sha256 == content_sha256(old)
    assert approve(client, envelope.id, 1, content_sha256(old)).status_code == 200
    assert plan_of(client, envelope.id)["approved"] is True
    r = client.post("/api/v1/codegen/code", json={"tp_id": envelope.id, "version": 1})
    assert r.status_code == 201, r.text


# ---------------------------------------------------------------- inspect current page, blocked origins


class CurrentRunner(FakeRunner):
    """The fake Runner plus the 6.7 endpoints: `page_url` is what the newest tab shows."""

    def __init__(self, exchange):
        super().__init__(exchange)
        self.page_url = SECOND_URL
        self.blocked: list[str] = []
        self.allowed: list[str] = []

    def publish(self, job_id, result):
        out = self.exchange / "out" / job_id
        out.mkdir(parents=True)
        (out / "result.json").write_text(result.model_dump_json())
        (out / "DONE").write_text("")

    def handler(self, request):
        path = request.url.path
        if path == "/blocked":
            return httpx.Response(200, json={"session_id": request.url.params["session_id"], "origins": self.blocked})
        if path == "/allow_origins":
            self.allowed = json.loads(request.content)["allowed_origins"]
            self.blocked = [o for o in self.blocked if o not in self.allowed]
            return httpx.Response(200, json={"applied": True})
        if path == "/inspect_current":
            body = json.loads(request.content)
            assert body["current_page"] is True and body["url"] == ""
            inspection = sample_inspection(body["job_id"], body["session_id"])
            inspection.requested_url = inspection.final_url = self.page_url
            if not self.page_url.startswith("http"):
                inspection.final_url, inspection.findings = None, []
                inspection.status, inspection.reason = InspectionStatus.unreachable, "no web page"
            self.publish(body["job_id"], InspectionResult(inspection=inspection, current_page=True))
            return httpx.Response(202, json={"job_id": body["job_id"], "queue_position": 0})
        return super().handler(request)


@pytest.fixture
def runner(tmp_path, monkeypatch):
    fake_runner = CurrentRunner(tmp_path / "exchange")
    monkeypatch.setattr(runner_client, "transport", httpx.MockTransport(fake_runner.handler))
    monkeypatch.setattr(jobs, "POLL_INTERVAL_S", 0.01)
    return fake_runner


def started_session(client) -> str:
    s = Ses(client)
    store_page(s.id, PAGE1, PAGE_URL)
    gates.record("G0", s.id, origin=PAGE_URL)
    return s.id


def inspect_current(client, session_id):
    r = client.post("/api/v1/inspection/inspect-current", json={"session_id": session_id})
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    text = client.get(f"/api/v1/inspection/events/{job_id}").text
    events = [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]
    return job_id, events[-1]


def test_current_page_is_stored_with_its_own_address(client, runner):
    session_id = started_session(client)
    job_id, last = inspect_current(client, session_id)
    assert last["event"] == "job_done", last
    stored = client.get(f"/api/v1/inspection/{job_id}").json()
    assert stored["requested_url"] == stored["final_url"] == SECOND_URL and stored["findings"]


@pytest.mark.parametrize(
    "url, code",
    [("http://elsewhere.test/x", "origin_not_approved"), ("chrome-error://chromewebdata/", "nothing_to_inspect")],
)
def test_unapproved_or_empty_current_page_stores_nothing(client, runner, url, code):
    session_id = started_session(client)
    runner.page_url = url
    job_id, last = inspect_current(client, session_id)
    assert last["event"] == "job_failed" and last["data"]["error"]["code"] == code, last
    assert client.get(f"/api/v1/inspection/{job_id}").status_code == 404
    assert not store.exists(f"inspections/{job_id}/screenshot.png")


def test_recovery_after_a_restart_keeps_the_origin_check(client, runner):
    session_id = started_session(client)
    inspection = sample_inspection("ins_01JD0000000000000000000007", session_id)
    inspection.final_url = "http://elsewhere.test/"
    runner.publish(inspection.inspection_id, InspectionResult(inspection=inspection, current_page=True))
    jobs.recover()
    assert jobs.load(inspection.inspection_id) is None


def test_inspect_current_needs_an_earlier_inspection(client, runner):
    session_id = client.post("/api/v1/session").json()["session_id"]
    r = client.post("/api/v1/inspection/inspect-current", json={"session_id": session_id})
    assert r.status_code == 409 and r.json()["error"]["code"] == "no_inspection"


def test_blocked_origin_is_listed_approved_and_allowed(client, runner):
    session_id = started_session(client)
    runner.blocked = ["http://other.test"]
    params = {"session_id": session_id}
    assert client.get("/api/v1/inspection/blocked", params=params).json()["origins"] == ["http://other.test"]

    before = store.list_dir("inspections")
    body = {"session_id": session_id, "origin": "http://not-blocked.test"}
    assert client.post("/api/v1/inspection/approve-origin", json=body).status_code == 409
    assert "http://not-blocked.test" not in gates.approved_origins(session_id)

    r = client.post("/api/v1/inspection/approve-origin", json=body | {"origin": "http://other.test"})
    assert r.status_code == 200 and r.json()["origins"] == []
    assert "http://other.test" in gates.approved_origins(session_id)
    assert "http://other.test" in runner.allowed
    # nothing was inspected by approving
    assert store.list_dir("inspections") == before


def test_blocked_is_empty_when_the_runner_is_down(client):
    session_id = started_session(client)
    r = client.get("/api/v1/inspection/blocked", params={"session_id": session_id})
    assert r.status_code == 200 and r.json()["origins"] == []
