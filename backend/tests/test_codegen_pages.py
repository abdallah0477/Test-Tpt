"""Story 6.8: generate and verify code across several pages -- the I/O matrix of the spec."""

import json
from pathlib import Path

import httpx
import pytest
from contracts import (
    DoneData,
    Gate,
    JobDoneEvent,
    LocatorCheckResult,
    MemberCount,
    TestCodeContent,
    TestPlanContent,
    VerifyLocatorsRequest,
    new_id,
    parse_event,
)
from fastapi.testclient import TestClient

from app.main import app
from app.utils import agent_loop, context, gates, model_client, runner_client, store
from app.v1.codegen import build, validate, verify
from tests.codegen_samples import codegen_inspection, full_plan, t
from tests.test_codegen import Setup, _no_model, generate

LOGIN = "http://localhost:5000/login"
ACCOUNT = "http://localhost:5000/account"


class FakeRunner:
    """Loads answer with the requested address; a current-page check answers with `shown`."""

    def __init__(self, exchange: Path):
        self.exchange = exchange
        self.requests: list[VerifyLocatorsRequest] = []
        self.shown = ACCOUNT
        self.counts: dict[str, int] = {}  # member -> count on a load; default 1
        self.loads: dict[str, str] = {}  # url -> final_url of a load

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/verify_locators":
            req = VerifyLocatorsRequest.model_validate(json.loads(request.content))
            self.requests.append(req)
            found = {} if req.current_page else self.counts
            result = LocatorCheckResult(
                job_id=req.job_id,
                session_id=req.session_id,
                final_url=self.shown if req.current_page else self.loads.get(req.url, req.url),
                counts=[MemberCount(member=x.member, match_count=found.get(x.member, 1)) for x in req.locators],
                browser_ms=10,
                status="ok",
            )
            out = self.exchange / "out" / req.job_id
            out.mkdir(parents=True)
            (out / "result.json").write_text(result.model_dump_json())
            (out / "DONE").write_text("")
            return httpx.Response(202, json={"job_id": req.job_id, "queue_position": 0})
        if request.url.path == "/events":
            job_id = request.url.params["job_id"]
            data = DoneData(result_kind="locator_check", result_id=job_id)
            done = JobDoneEvent(job_id=job_id, step="done", data=data)
            text = f"event: {done.event}\ndata: {done.model_dump_json()}\n\n"
            return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})
        return httpx.Response(404)


@pytest.fixture
def runner(tmp_path, monkeypatch):
    fake = FakeRunner(tmp_path / "exchange")
    monkeypatch.setattr(runner_client, "transport", httpx.MockTransport(fake.handler))
    monkeypatch.setattr(verify, "POLL_INTERVAL_S", 0.01)
    return fake


@pytest.fixture
def client(runner, monkeypatch):
    monkeypatch.setattr(model_client, "call", _no_model)
    monkeypatch.setattr(agent_loop, "run", _no_model)
    with TestClient(app) as c:
        yield c


def page(inspection_id: str, session_id: str, url: str):
    inspection = codegen_inspection(inspection_id, session_id)
    inspection.requested_url = inspection.final_url = url
    return inspection


def two_page_plan(first: str, second: str) -> TestPlanContent:
    return TestPlanContent.model_validate(
        {
            "inspection_id": first,
            "more_inspection_ids": [second],
            "goal": "sign in and continue",
            "cases": [
                {
                    "tc_id": "tc_1",
                    "title": "Continue after signing in",
                    "steps": [
                        {"action": "fill", "target": t(first, "f_001"), "value": "a@b.c"},
                        {"action": "click", "target": t(first, "f_003")},
                        {"action": "click", "target": t(second, "f_003")},
                    ],
                    "expected": [{"target": t(second, "f_007"), "check": "visible", "basis": "observed"}],
                }
            ],
        }
    )


class Pages:
    """Two stored Inspections and an approved plan across them."""

    def __init__(self, second_url: str = ACCOUNT, *, g0: bool = True):
        self.ses, self.tp = new_id("ses"), new_id("tp")
        self.first, self.second = new_id("ins"), new_id("ins")
        for inspection_id, url in ((self.first, LOGIN), (self.second, second_url)):
            store.write_once(context.inspection_path(inspection_id), page(inspection_id, self.ses, url))
        envelope = store.append_version(
            "test_plan", self.tp, two_page_plan(self.first, self.second), session_id=self.ses, created_by="tester"
        )
        gates.record(
            Gate.G1,
            self.ses,
            target={"kind": "test_plan", "id": self.tp, "version": envelope.version},
            content_sha256=envelope.content_sha256,
        )
        if g0:
            gates.record(Gate.G0, self.ses, origin=LOGIN)


def generated(client, **kwargs) -> tuple[Pages, dict]:
    s = Pages(**kwargs)
    r = generate(client, s.tp, 1)
    assert r.status_code == 201, r.text
    return s, r.json()


def run(client, code_id: str, current_page_of: str | None = None, version: int = 1) -> dict:
    """Verify, read the SSE stream to its end, and return the live record."""
    body = {"version": version, "current_page_of": current_page_of}
    r = client.post(f"/api/v1/codegen/code/{code_id}/verify", json=body)
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    stream = client.get(f"/api/v1/codegen/events/{job_id}").text
    events = [parse_event(line[5:].strip()) for line in stream.splitlines() if line.startswith("data:")]
    assert {e.job_id for e in events} == {job_id} and events[-1].event == "job_done", events
    return client.get(f"/api/v1/codegen/code/{code_id}/validation", params={"version": version}).json()["live"]


def approve(client, body: dict):
    return client.post(
        f"/api/v1/codegen/code/{body['code_id']}/approve",
        json={"version": body["version"], "content_sha256": body["content_sha256"]},
    )


def names(body: dict) -> list[list[str]]:
    return [[m["name"] for m in po["members"]] for po in body["content"]["page_objects"]]


def test_two_page_generate(client):
    s, body = generated(client)
    content = body["content"]
    assert [(p["class_name"], p["module"], p["inspection_id"]) for p in content["page_objects"]] == [
        ("LoginPage", "login_page", s.first),
        ("AccountPage", "account_page", s.second),
    ]
    assert names(body) == [["email_input", "sign_in_button"], ["sign_in_button_2", "element_4"]]
    assert [f["path"] for f in body["files"]] == [
        "pages/login_page.py",
        "pages/account_page.py",
        "tests/test_login_page.py",
    ]
    test_file = body["files"][-1]["text"]
    assert "from pages.account_page import AccountPage\nfrom pages.login_page import LoginPage\n" in test_file
    assert (
        "    login_page = LoginPage(page)\n"
        "    account_page = AccountPage(page)\n"
        "    login_page.open()\n"
        '    login_page.email_input.fill("a@b.c")\n'
        "    login_page.sign_in_button.click()\n"
        "    account_page.sign_in_button_2.click()\n"
        "    expect(account_page.element_4).to_be_visible()\n"
    ) in test_file
    assert test_file.count(".open()") == 1
    assert [d["id"] for d in body["derived_from"]] == [s.tp, s.first, s.second]
    static = client.get(f"/api/v1/codegen/code/{body['code_id']}/validation").json()["static"]
    assert static["passed"] is True, static["problems"]
    assert client.get(f"/api/v1/codegen/code/{body['code_id']}").json()["warnings"] == []


def test_same_address_twice(client):
    _, body = generated(client, second_url=LOGIN)
    assert [(p["class_name"], p["module"]) for p in body["content"]["page_objects"]] == [
        ("LoginPage", "login_page"),
        ("LoginPage2", "login_page_2"),
    ]
    static = client.get(f"/api/v1/codegen/code/{body['code_id']}/validation").json()["static"]
    assert static["passed"] is True, static["problems"]


def test_similar_addresses_get_distinct_names():
    long = "http://x/" + "a" * 60
    urls = ["http://x/my-account", "http://x/my_account", "http://x/x1", "http://x/x_1", long, long]
    found = build.unique_page_names(urls)
    classes, modules = zip(*found, strict=True)
    assert len(set(classes)) == len(set(modules)) == len(urls)
    assert all(len(name) <= 40 for name in (*classes, *modules))


def test_page_imports_pass_ruff_whatever_the_names():
    """Module names that sort differently as text and as numbers, with and without suffixes."""
    paths = ["a10", "a2", "a-b", "ab", "404", "5", "home", "x", "x", "x_1", "x10", "x2"]
    sessions = new_id("ses")
    pages = [page(new_id("ins"), sessions, f"http://x/{p}") for p in paths]
    steps = [{"action": "click", "target": t(p.inspection_id, "f_003")} for p in pages]
    plan = TestPlanContent.model_validate(
        {
            "inspection_id": pages[0].inspection_id,
            "more_inspection_ids": [p.inspection_id for p in pages[1:]],
            "cases": [
                {
                    "tc_id": "tc_1",
                    "title": "Every page",
                    "steps": steps,
                    "expected": [{"check": "url_contains", "value": "x", "basis": "tester_confirmed"}],
                }
            ],
        }
    )
    content = build.build("tp_X", 1, plan, pages[0], more=pages[1:])
    assert validate.run_checks(content, *pages) == []


def test_static_check_uses_each_members_own_page(client):
    s, body = generated(client)
    content = TestCodeContent.model_validate(body["content"])
    first, second = page(s.first, s.ses, LOGIN), page(s.second, s.ses, ACCOUNT)
    second.findings = [f for f in second.findings if f.finding_id != "f_007"]  # page 1 still has an f_007
    problems = validate.check_locators(content, first, second)
    assert [(p.member, p.file) for p in problems] == [("element_4", "pages/account_page.py")]
    other = validate.check_allowlist("tests/x.py", "from pages.other_page import OtherPage\n", "login_page")
    assert [p.rule for p in other] == ["allowlist"]


def test_all_pages_loadable(client, runner):
    _, body = generated(client)
    live = run(client, body["code_id"])
    assert [(r.url, r.current_page) for r in runner.requests] == [(LOGIN, False), (ACCOUNT, False)]
    assert [[x.member for x in r.locators] for r in runner.requests] == names(body)  # each page its own members
    assert live["passed"] is True and live["problems"] == [] and live["browser_ms"] == 20
    assert [(p["url"], p["mode"], p["passed"]) for p in live["pages"]] == [
        (LOGIN, "address", True),
        (ACCOUNT, "address", True),
    ]
    assert [c["member"] for c in live["counts"]] == [n for members in names(body) for n in members]
    assert approve(client, body).status_code == 200


def test_state_only_page_then_verified_by_hand(client, runner):
    s, body = generated(client)
    runner.counts = {"sign_in_button_2": 0, "element_4": 0}
    live = run(client, body["code_id"])
    assert live["passed"] is False
    assert [p["passed"] for p in live["pages"]] == [True, False]
    assert {p["member"] for p in live["problems"]} == {"sign_in_button_2", "element_4"}
    assert all("Verify current page" in p["message"] for p in live["problems"])
    assert approve(client, body).status_code == 409

    runner.shown = ACCOUNT + "?step=2#done"  # query and fragment don't matter
    live = run(client, body["code_id"], s.second)
    sent = runner.requests[-1]
    assert sent.current_page is True and sent.url == "" and [x.member for x in sent.locators] == names(body)[1]
    assert live["passed"] is True, live["problems"]
    assert [(p["mode"], p["passed"]) for p in live["pages"]] == [("address", True), ("current", True)]
    assert approve(client, body).status_code == 200


def test_a_page_not_yet_checked_keeps_the_record_failed(client, runner):
    s, body = generated(client)
    live = run(client, body["code_id"], s.second)
    assert live["passed"] is False
    assert [p["inspection_id"] for p in live["pages"]] == [s.second]
    assert [p["rule"] for p in live["problems"]] == ["not_checked"]
    assert live["problems"][0]["message"].startswith(f"Page 1 ({LOGIN}): ")
    assert approve(client, body).status_code == 409


def test_wrong_page_shown(client, runner):
    s, body = generated(client)
    run(client, body["code_id"])
    runner.shown = LOGIN
    live = run(client, body["code_id"], s.second)
    assert live["passed"] is False and [p["passed"] for p in live["pages"]] == [True, False]
    [problem] = live["problems"]
    assert problem["rule"] == "address" and LOGIN in problem["message"] and ACCOUNT in problem["message"]
    assert live["pages"][1]["counts"] is None
    assert len(store.read_jsonl(validate.validation_path(body["code_id"]))) == 3  # static, live, live: recorded


def test_current_page_on_an_unapproved_origin(client, runner):
    s, body = generated(client)
    runner.shown = "http://elsewhere.test/account"
    live = run(client, body["code_id"], s.second)
    page_two = live["pages"][0]
    assert page_two["passed"] is False and page_two["counts"] is None and page_two["final_url"] is None
    assert "not approved" in page_two["problems"][0]["message"]


def test_loading_needs_g0_for_every_pages_origin(client, runner):
    _, body = generated(client, second_url="http://other.test/account")
    r = client.post(f"/api/v1/codegen/code/{body['code_id']}/verify", json={"version": 1})
    assert r.status_code == 403 and runner.requests == []
    live = client.get(f"/api/v1/codegen/code/{body['code_id']}/validation").json()["live"]
    assert live["passed"] is False and [p["rule"] for p in live["problems"]] == ["not_checked", "gate"]


def test_verify_a_page_the_code_does_not_have(client, runner):
    _, body = generated(client)
    r = client.post(
        f"/api/v1/codegen/code/{body['code_id']}/verify", json={"version": 1, "current_page_of": new_id("ins")}
    )
    assert r.status_code == 404 and r.json()["error"]["code"] == "page_not_in_code"


def test_swap_on_page_two(client, runner):
    s = Pages()
    second = page(new_id("ins"), s.ses, ACCOUNT)
    plan = two_page_plan(s.first, second.inspection_id).model_dump(mode="json")
    plan["cases"][0]["steps"].append({"action": "press", "target": t(second.inspection_id, "f_002"), "value": "Enter"})
    store.write_once(context.inspection_path(second.inspection_id), second)
    envelope = store.append_version(
        "test_plan", s.tp, TestPlanContent.model_validate(plan), session_id=s.ses, created_by="tester"
    )
    gates.record(
        Gate.G1,
        s.ses,
        target={"kind": "test_plan", "id": s.tp, "version": envelope.version},
        content_sha256=envelope.content_sha256,
    )
    body = generate(client, s.tp, envelope.version).json()
    run(client, body["code_id"])

    member = "password_input"
    r = client.put(
        f"/api/v1/codegen/code/{body['code_id']}/members/{member}",
        json={"strategy": "css", "args": {"selector": "#pw"}},
        headers={"If-Match": "1"},
    )
    assert r.status_code == 200, r.text
    swapped = r.json()
    assert swapped["version"] == 2 and swapped["approved"] is False
    before = {m["name"]: m for po in body["content"]["page_objects"] for m in po["members"]}
    after = {m["name"]: m for po in swapped["content"]["page_objects"] for m in po["members"]}
    assert [n for n in before if before[n] != after[n]] == [member] and after[member]["swapped"] is True
    records = client.get(f"/api/v1/codegen/code/{body['code_id']}/validation", params={"version": 2}).json()
    assert records["static"] is None and records["live"] is None
    assert [d["id"] for d in swapped["derived_from"][2:]] == [s.first, second.inspection_id]

    again = generate(client, s.tp, envelope.version).json()  # regeneration keeps the swap
    assert again["changed"] is False and again["version"] == 2


def test_one_page_code_has_no_new_fields(client, runner):
    s = Setup()
    s.plan_version(full_plan(s.ins))
    gates.record(Gate.G0, s.ses, origin=LOGIN)
    body = generate(client, s.tp, 1).json()
    stored = store.read_version("test_code", body["code_id"])
    assert "inspection_id" not in stored.content["page_objects"][0]
    assert [f["path"] for f in body["files"]] == ["pages/login_page.py", "tests/test_login_page.py"]
    assert "    p = LoginPage(page)\n    p.open()\n" in body["files"][1]["text"]
    static = client.get(f"/api/v1/codegen/code/{body['code_id']}/validation").json()["static"]
    assert "pages" not in static
    live = run(client, body["code_id"])
    assert live["passed"] is True and len(live["pages"]) == 1
    assert approve(client, body).status_code == 200
