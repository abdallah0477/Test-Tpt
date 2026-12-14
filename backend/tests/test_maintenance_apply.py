"""Story 8.5: approve one exact repair version (G5) and apply it to the code it compared.

Uses the demo pages of test_maintenance (Story 8.2) and the fake Runner of test_codegen_verify.
"""

import pytest
from contracts import (
    FindingRef,
    Gate,
    Inspection,
    LocatorStrategy,
    TestCodeContent,
    TestPlanContent,
    VersionRef,
    canonical_json,
    content_sha256,
    parse_event,
)
from fastapi.testclient import TestClient

from app.main import app
from app.utils import agent_loop, gates, model_client, store
from app.utils.code_render import render_code
from app.v1.codegen import build
from app.v1.maintenance import apply as applying
from app.v1.maintenance.compare import compare
from tests import test_codegen_verify as live
from tests.test_codegen import _no_model
from tests.test_maintenance import (
    API,
    CODE,
    NEW_LOGIN,
    NEW_SUCCESS,
    OLD_LOGIN,
    OLD_SUCCESS,
    REMEMBER,
    SES,
    SITE,
    TP,
    answer,
    body,
    demo_code,
    demo_plan,
    demo_rescans,
    inspection,
    link,
    login,
    new_login,
    new_ref,
    new_success,
    old_login,
    old_success,
    put,
)

NEWER_LOGIN, NEWER_SUCCESS = "ins_01JD0000000000000000000031", "ins_01JD0000000000000000000032"
CODEGEN = "/api/v1/codegen"


@pytest.fixture
def runner(tmp_path, monkeypatch):
    return live.runner.__wrapped__(tmp_path, monkeypatch)


@pytest.fixture
def client(runner, monkeypatch):
    monkeypatch.setattr(model_client, "call", _no_model)
    monkeypatch.setattr(agent_loop, "run", _no_model)
    with TestClient(app) as c:
        yield c


def approve(client, rep: dict, **changes):
    payload = {"version": rep["version"], "content_sha256": rep["content_sha256"], **changes}
    return client.post(f"{API}/repairs/{rep['repair_id']}/approve", json=payload)


def error(response, status: int, code: str) -> dict:
    assert (response.status_code, response.json()["error"]["code"]) == (status, code), response.text
    return response.json()["error"]


def recorded(gate: Gate) -> list:
    return [a for a in gates.approvals(SES) if a.gate is gate]


def rescanned(client, version: int = 1) -> dict:
    response = client.post(f"{API}/rescans", json=body(version=version))
    assert response.status_code == 201, response.text
    return response.json()


def answered(client) -> dict:
    """The demo repair with the ambiguous checkbox answered (its second version)."""
    demo_code()
    demo_rescans()
    rep = rescanned(client)
    response = answer(client, rep["repair_id"], REMEMBER, new_ref("f_004"), 1)
    assert response.status_code == 201, response.text
    return response.json()


def code(version: int | None = None) -> TestCodeContent:
    return TestCodeContent.model_validate(store.read_version("test_code", CODE, version).content)


def members(content: TestCodeContent) -> dict:
    return {m.name: m for po in content.page_objects for m in po.members}


# ---------------------------------------------------------------- approve


def test_approve_applies_the_demo_repair(client):
    rep = answered(client)
    v1 = code(1)

    response = approve(client, rep)

    assert response.status_code == 201, response.text
    applied = response.json()
    assert applied["code"] == {"kind": "test_code", "id": CODE, "version": 2}
    assert (applied["repair_id"], applied["repair_version"], applied["repair_sha256"]) == (
        rep["repair_id"],
        2,
        rep["content_sha256"],
    )
    envelope = store.read_version("test_code", CODE, 2)
    assert (envelope.created_by, envelope.content_sha256) == ("maintenance", applied["code_sha256"])
    assert VersionRef(kind="repair", id=rep["repair_id"], version=2) in envelope.derived_from
    v2 = code(2)

    # only where the page objects point changed
    assert canonical_json(v2.model_dump(mode="json")["cases"]) == canonical_json(v1.model_dump(mode="json")["cases"])
    assert (v2.tp_id, v2.plan_version, v2.inspection_id) == (TP, 1, NEW_LOGIN)
    assert [(po.class_name, po.module, po.inspection_id, po.url, po.repaired_from) for po in v2.page_objects] == [
        ("LoginPage", "login_page", NEW_LOGIN, f"{SITE}/modified/login.html", OLD_LOGIN),
        ("SuccessPage", "success_page", NEW_SUCCESS, f"{SITE}/modified/success.html", OLD_SUCCESS),
    ]
    old, new = members(v1), members(v2)
    assert list(new) == list(old)

    username = new["username_input"]
    assert (username.finding.inspection_id, username.repaired_from.inspection_id) == (NEW_LOGIN, OLD_LOGIN)
    assert (username.strategy, username.args, username.broken) == (old["username_input"].strategy,
                                                                    old["username_input"].args, False)  # fmt: skip
    remember = new["remember_me_checkbox"]
    assert remember.finding.model_dump() == new_ref("f_004")
    assert remember.args == {"role": "checkbox", "name": "Remember me for 30 days", "exact": True}
    sign_in = next(m for m in new.values() if m.repaired_from == old_ref("f_004"))
    assert (sign_in.finding.model_dump(), sign_in.args["name"]) == (new_ref("f_005"), "Log in")
    sign_out = next(m for m in new.values() if m.repaired_from and m.repaired_from.inspection_id == OLD_SUCCESS)
    assert (sign_out.finding.model_dump(), sign_out.args["name"]) == (new_ref("f_001", NEW_SUCCESS), "Sign out")
    # no replacement: kept on its old FindingRef and locator, marked broken
    forgot = new["forgot_password_link"]
    assert forgot.broken and forgot.repaired_from is None
    assert forgot.model_dump(exclude={"broken"}) == old["forgot_password_link"].model_dump(exclude={"broken"})

    # the start page is opened at its new address
    files = render_code(v2)
    assert f"{SITE}/modified/login.html" in files["pages/login_page.py"]

    # G5 on that repair version, G2 on the new code version; no validation, no G3
    g5 = recorded(Gate.G5)
    assert [(a.target, a.content_sha256) for a in g5] == [
        (VersionRef(kind="repair", id=rep["repair_id"], version=2), rep["content_sha256"])
    ]
    g2 = recorded(Gate.G2)
    assert [(a.target, a.content_sha256) for a in g2] == [
        (VersionRef(kind="test_code", id=CODE, version=2), envelope.content_sha256)
    ]
    assert recorded(Gate.G3) == []
    assert store.read_jsonl(f"artifacts/test_code/{CODE}/validation.jsonl") == []

    # cases needing a plan edit are listed, not edited
    assert [(c["tc_id"], c["reason"], c["detail"]) for c in applied["needs_plan_edit"]] == [
        ("tc_1", "goto", f"{SITE}/original/login.html"),
        ("tc_1", "broken_member", "LoginPage.forgot_password_link"),
        ("tc_2", "url_contains", "/original/login.html"),
    ]
    # the repair says it was applied; it takes no more answers or rescans
    got = client.get(f"{API}/repairs/{rep['repair_id']}").json()
    assert got["applied"] == applied
    error(answer(client, rep["repair_id"], REMEMBER, "none", 2), 409, "repair_applied")
    error(client.post(f"{API}/rescans", json=body()), 409, "repair_applied")
    assert store.list_versions("repair", rep["repair_id"]) == [1, 2]
    # the code version it was applied to is untouched
    assert code(1) == v1


def old_ref(finding_id, inspection_id=OLD_LOGIN):
    return FindingRef(inspection_id=inspection_id, finding_id=finding_id)


def test_applied_already_returns_the_same_code_version(client):
    rep = answered(client)
    first = approve(client, rep)
    assert first.status_code == 201
    again = approve(client, rep)
    assert again.status_code == 200
    assert again.json() == first.json()
    assert store.list_versions("test_code", CODE) == [1, 2]
    assert len(recorded(Gate.G5)) == 1 and len(recorded(Gate.G2)) == 1
    # another version of an applied repair is refused
    error(approve(client, rep, version=1, content_sha256="0" * 64), 409, "repair_applied")


def test_stale_repair_version_or_hash_records_nothing(client):
    rep = answered(client)
    v1 = client.get(f"{API}/repairs/{rep['repair_id']}?version=1").json()
    details = error(approve(client, v1), 409, "content_mismatch")["details"]
    assert details["latest_version"] == 2
    error(approve(client, rep, content_sha256="0" * 64), 409, "content_mismatch")
    error(approve(client, rep, version=9), 404, "version_not_found")
    error(client.post(f"{API}/repairs/rep_01JD0000000000000000000099/approve",
                      json={"version": 1, "content_sha256": "0" * 64}), 404, "repair_not_found")  # fmt: skip
    assert recorded(Gate.G5) == [] and recorded(Gate.G2) == []
    assert store.list_versions("test_code", CODE) == [1]
    assert client.get(f"{API}/repairs/{rep['repair_id']}").json()["applied"] is None


def test_code_moved_since_the_compare_writes_nothing(client):
    rep = answered(client)
    store.append_version("test_code", CODE, code(1), session_id=SES, created_by="tester")
    details = error(approve(client, rep), 409, "code_changed")["details"]
    assert details == {"code_version": 1, "latest_code_version": 2}
    assert recorded(Gate.G5) == []
    assert store.list_versions("test_code", CODE) == [1, 2]


def test_nothing_to_apply(client):
    demo_code()
    put(inspection(NEW_LOGIN, "original/login.html", old_login()))
    put(inspection(NEW_SUCCESS, "original/success.html", old_success()))
    rep = rescanned(client)
    error(approve(client, rep), 409, "nothing_to_apply")
    assert recorded(Gate.G5) == []
    assert store.list_versions("test_code", CODE) == [1]


@pytest.mark.parametrize("choice", [None, "skip", "none"])
def test_an_unrepaired_member_stays_broken(client, choice):
    demo_code()
    demo_rescans()
    rep = rescanned(client)
    if choice is not None:
        response = answer(client, rep["repair_id"], REMEMBER, choice, 1)
        assert response.status_code == 201
        rep = response.json()
    assert approve(client, rep).status_code == 201
    remember = members(code(2))["remember_me_checkbox"]
    assert remember.broken and remember.finding == old_ref("f_003")
    assert remember.args == members(code(1))["remember_me_checkbox"].args


def test_a_swapped_locator_that_still_holds_stays_swapped():
    content, _ = demo_code()
    page = content.page_objects[0]
    index = next(i for i, m in enumerate(page.members) if m.name == "username_input")
    page.members[index] = page.members[index].model_copy(
        update={"strategy": LocatorStrategy.label, "args": {"text": "Username", "exact": True}, "swapped": True}
    )
    rescans = demo_rescans()
    sources = [Inspection.model_validate(store.read_json(f"inspections/{i}/inspection.json"))
               for i in (OLD_LOGIN, OLD_SUCCESS)]  # fmt: skip
    repair = compare(CODE, 1, content, sources, rescans, margin=0.1, threshold=0.6)
    result = members(applying.apply(content, repair))["username_input"]
    assert (result.swapped, result.strategy.value, result.finding.inspection_id) == (True, "label", NEW_LOGIN)


# ---------------------------------------------------------------- never repaired code


def test_code_never_repaired_has_no_new_fields():
    content, _ = demo_code()
    dumped = content.model_dump(mode="json")
    assert all("repaired_from" not in po and "broken" not in str(po) for po in dumped["page_objects"])
    assert store.read_version("test_code", CODE, 1).content_sha256 == content_sha256(dumped)


# ---------------------------------------------------------------- regeneration keeps the repair


def store_plan(plan: TestPlanContent, version: int = 1) -> None:
    stored = store.append_version("test_plan", TP, plan, session_id=SES, created_by="tester")
    assert stored.version == version
    gates.record(Gate.G1, SES, target=VersionRef(kind="test_plan", id=TP, version=version),
                 content_sha256=stored.content_sha256)  # fmt: skip


def test_regenerate_after_repair_keeps_the_repaired_locators(client):
    store_plan(demo_plan())
    rep = answered(client)
    assert approve(client, rep).status_code == 201

    response = client.post(f"{CODEGEN}/code", json={"tp_id": TP, "version": 1})

    assert response.status_code == 200, response.text  # the same content: nothing new
    assert response.json()["version"] == 2 and response.json()["changed"] is False
    warnings = response.json()["warnings"]
    assert [(w["code"], w["member"]) for w in warnings] == [("broken_member", "forgot_password_link")]

    # a plan edit drops the case that used the broken member: the rest of the repair is kept
    plan = demo_plan().model_dump(mode="json")
    plan["cases"] = plan["cases"][1:]
    store_plan(TestPlanContent.model_validate(plan), 2)
    response = client.post(f"{CODEGEN}/code", json={"tp_id": TP, "version": 2})
    assert response.status_code == 201, response.text
    assert response.json()["warnings"] == []
    v3 = code(3)
    assert v3.inspection_id == NEW_LOGIN
    assert [po.url for po in v3.page_objects] == [f"{SITE}/modified/login.html", f"{SITE}/modified/success.html"]
    assert members(v3) == {n: m for n, m in members(code(2)).items() if n != "forgot_password_link"}
    static = client.get(f"{CODEGEN}/code/{CODE}/validation", params={"version": 3}).json()["static"]
    assert static["passed"], static["problems"]


def test_new_target_on_a_repaired_page_is_broken():
    """A target the repaired code did not have yet has no counterpart on the new page."""
    sources = [
        put(inspection(OLD_LOGIN, "original/login.html", old_login())),
        put(inspection(OLD_SUCCESS, "original/success.html", old_success())),
    ]
    rescans = demo_rescans()
    full = demo_plan()
    reduced = TestPlanContent.model_validate({**full.model_dump(mode="json"),
                                              "cases": full.model_dump(mode="json")["cases"][1:]})  # fmt: skip
    before = build.build(TP, 1, reduced, sources[0], more=sources[1:])
    repaired = applying.apply(before, compare(CODE, 1, before, sources, rescans, margin=0.1, threshold=0.6))
    assert "forgot_password_link" not in members(repaired)

    rebuilt = build.build(TP, 2, full, sources[0], repaired, more=sources[1:])

    forgot = members(rebuilt)["forgot_password_link"]
    assert (forgot.finding, forgot.broken, forgot.repaired_from) == (old_ref("f_005"), True, None)
    assert rebuilt.inspection_id == NEW_LOGIN
    assert [po.inspection_id for po in rebuilt.page_objects] == [NEW_LOGIN, NEW_SUCCESS]
    kept = {n: m for n, m in members(rebuilt).items() if n != "forgot_password_link"}
    assert kept == members(repaired)


# ---------------------------------------------------------------- comparing a repaired version again


def test_a_repaired_version_can_be_compared_and_repaired_again(client):
    rep = answered(client)
    assert approve(client, rep).status_code == 201
    # the forgot-password link is back on the newer pages
    put(inspection(NEWER_LOGIN, "modified/login.html", [*new_login(), link_back()]))
    put(inspection(NEWER_SUCCESS, "modified/success.html", new_success()))

    response = client.post(f"{API}/rescans", json=body(((NEW_LOGIN, NEWER_LOGIN), (NEW_SUCCESS, NEWER_SUCCESS)),
                                                       version=2))  # fmt: skip
    assert response.status_code == 201, response.text
    second = response.json()
    assert second["repair_id"] != rep["repair_id"]
    forgot = next(m for m in second["content"]["members"] if m["name"] == "forgot_password_link")
    assert forgot["old_finding"] == login("f_005") and forgot["status"] == "changed"

    assert approve(client, second).status_code == 201
    v3 = members(code(3))
    assert not v3["forgot_password_link"].broken
    assert v3["forgot_password_link"].finding == old_ref("f_006", NEWER_LOGIN)
    assert v3["forgot_password_link"].repaired_from == old_ref("f_005")
    assert v3["username_input"].repaired_from == old_ref("f_001")  # still the plan's
    assert code(3).page_objects[0].repaired_from == OLD_LOGIN


def link_back():
    return link("f_006", "Forgot your password?", "form#login", 'a[href="#forgot"]')


# ---------------------------------------------------------------- the applied version can run


def verify(client, version: int) -> dict:
    response = client.post(f"{CODEGEN}/code/{CODE}/verify", json={"version": version})
    assert response.status_code == 202, response.text
    stream = client.get(f"{CODEGEN}/events/{response.json()['job_id']}")
    events = [parse_event(line[5:].strip()) for line in stream.text.splitlines() if line.startswith("data:")]
    assert events[-1].event == "job_done", events[-1]
    return client.get(f"{CODEGEN}/code/{CODE}/validation", params={"version": version}).json()


def run_ready(client, runner, version: int) -> None:
    """Static check, live check on the new pages, G3: then the version may run."""
    static = client.post(f"{CODEGEN}/code/{CODE}/validate", json={"version": version})
    assert static.status_code == 200, static.text
    assert static.json()["passed"], static.json()["problems"]
    got = verify(client, version)
    assert got["live"]["passed"], got["live"]["problems"]
    envelope = store.read_version("test_code", CODE, version)
    g3 = client.post(
        "/api/v1/execution/approve",
        json={"code_id": CODE, "version": version, "content_sha256": envelope.content_sha256},
    )
    assert g3.status_code == 200, g3.text
    gates.require("execution.run", SES, CODE, version)


def test_an_applied_two_page_version_validates_verifies_and_can_run(client, runner):
    gates.record(Gate.G0, SES, origin=SITE)
    rep = answered(client)
    assert approve(client, rep).status_code == 201
    with pytest.raises(gates.GateError):
        gates.require("execution.run", SES, CODE, 2)  # no checks, no G3 yet

    run_ready(client, runner, 2)

    static = client.get(f"{CODEGEN}/code/{CODE}/validation", params={"version": 2}).json()["static"]
    assert [(w["rule"], w["member"]) for w in static["warnings"]] == [("broken_member", "forgot_password_link")]
    live = client.get(f"{CODEGEN}/code/{CODE}/validation", params={"version": 2}).json()["live"]
    assert [(w["rule"], w["member"]) for w in live["warnings"]] == [("broken_member", "forgot_password_link")]
    # the broken member is not sent to the Runner; the others are, at the new addresses
    assert [r.url for r in runner.requests] == [f"{SITE}/modified/login.html", f"{SITE}/modified/success.html"]
    sent = [x.member for r in runner.requests for x in r.locators]
    assert "forgot_password_link" not in sent and "remember_me_checkbox" in sent
    # swapping a broken member's locator is refused
    swap = client.put(
        f"{CODEGEN}/code/{CODE}/members/forgot_password_link",
        json={"strategy": "css", "args": {"selector": 'a[href="#"]'}},
        headers={"If-Match": "2"},
    )
    error(swap, 409, "member_broken")


def test_an_applied_one_page_version_validates_verifies_and_can_run(client, runner):
    gates.record(Gate.G0, SES, origin=SITE)
    source = put(inspection(OLD_LOGIN, "original/login.html", old_login()))
    plan = demo_plan().model_dump(mode="json")
    plan.pop("more_inspection_ids")
    plan["cases"] = [plan["cases"][2]]
    content = build.build(TP, 1, TestPlanContent.model_validate(plan), source)
    assert content.page_objects[0].inspection_id is None
    store.append_version("test_code", CODE, content, session_id=SES, created_by="codegen")
    put(inspection(NEW_LOGIN, "modified/login.html", new_login()))
    response = client.post(f"{API}/rescans", json=body(((OLD_LOGIN, NEW_LOGIN),)))
    assert response.status_code == 201, response.text
    # the only member is unchanged, but the address moved
    assert approve(client, response.json()).status_code == 201

    v2 = code(2)
    assert (v2.inspection_id, v2.page_objects[0].inspection_id) == (NEW_LOGIN, None)
    assert (v2.page_objects[0].url, v2.page_objects[0].repaired_from) == (f"{SITE}/modified/login.html", OLD_LOGIN)
    run_ready(client, runner, 2)
