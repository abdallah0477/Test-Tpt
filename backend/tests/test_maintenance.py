"""Story 8.2: compare a code version with new Inspections of its pages.

The demo Findings copy what the Runner extracts from demo-site/ (fingerprints and locators).
"""

import pytest
from contracts import (
    Finding,
    Inspection,
    LocatorStrategy,
    MemberStatus,
    RepairContent,
    TestCodeContent,
    TestPlanContent,
    utc_now,
)
from fastapi.testclient import TestClient

from app.main import app
from app.utils import store
from app.utils.config import get_config
from app.v1.codegen import build
from app.v1.maintenance import matching
from app.v1.maintenance.compare import compare

SES = "ses_01JD0000000000000000000001"
OTHER_SES = "ses_01JD0000000000000000000002"
CODE = "code_01JD0000000000000000000001"
TP = "tp_01JD0000000000000000000001"
OLD_LOGIN, OLD_SUCCESS = "ins_01JD0000000000000000000011", "ins_01JD0000000000000000000012"
NEW_LOGIN, NEW_SUCCESS = "ins_01JD0000000000000000000021", "ins_01JD0000000000000000000022"
SITE = "http://demo-site:8090"
API = "/api/v1/maintenance"


# ---------------------------------------------------------------- the demo pages' Findings


def element(finding_id, tag, locators, *, role=None, name=None, label=None, type=None, id=None, testid=None,
            container="form#login") -> dict:  # fmt: skip
    fingerprint = {
        "role": role,
        "accessible_name": name,
        "tag": tag,
        "type": type,
        "container": container,
        "id": id,
        "data_testid": testid,
        "label": label,
    }
    return {
        "finding_id": finding_id,
        "tag": tag,
        "type": type,
        "role": role,
        "accessible_name": name,
        "label": label,
        "container": container,
        "visibility": "visible",
        "fingerprint": fingerprint,
        "locators": [
            {"strategy": s, "args": a, "match_count": n, "rank": i, "reliability": "High" if n == 1 else "Low"}
            for i, (s, a, n) in enumerate(locators, start=1)
        ],
    }


def by_role(role, name, count=1):
    return ("role", {"role": role, "name": name, "exact": True}, count)


def by_label(text):
    return ("label", {"text": text, "exact": True}, 1)


def by_css(selector, count=1):
    return ("css", {"selector": selector}, count)


def username():
    return element(
        "f_001",
        "input",
        [by_role("textbox", "Username"), by_label("Username"), by_css("#username")],
        role="textbox",
        name="Username",
        label="Username",
        type="text",
        id="username",
    )


def password():
    return element(
        "f_002",
        "input",
        [by_label("Password"), by_css("#password")],
        name="Password",
        label="Password",
        type="password",
        id="password",
    )


def checkbox(finding_id, name, element_id, shared=1):
    return element(
        finding_id,
        "input",
        [by_role("checkbox", name), by_label(name), by_css(f"#{element_id}"), by_css('input[type="checkbox"]', shared)],
        role="checkbox",
        name=name,
        label=name,
        type="checkbox",
        id=element_id,
    )


def button(finding_id, name, testid):
    return element(
        finding_id,
        "button",
        [by_role("button", name), ("test_id", {"test_id": testid}, 1), by_css("#login-btn")],
        role="button",
        name=name,
        type="submit",
        id="login-btn",
        testid=testid,
    )


def link(finding_id, name, container, *css):
    return element(
        finding_id,
        "a",
        [by_role("link", name), *(by_css(s) for s in css)],
        role="link",
        name=name,
        id="logout" if "#logout" in css else None,
        container=container,
    )


def old_login():
    return [
        username(),
        password(),
        checkbox("f_003", "Remember me", "remember"),
        button("f_004", "Sign in", "login-submit"),
        link("f_005", "Forgot password?", "form#login", 'a[href="#"]'),
    ]


def new_login():
    return [
        username(),
        password(),
        checkbox("f_003", "Remember me on this device", "remember-device", shared=2),
        checkbox("f_004", "Remember me for 30 days", "remember-30", shared=2),
        button("f_005", "Log in", "signin-submit"),
    ]


def old_success():
    return [link("f_001", "Log out", "main", "#logout")]


def new_success():
    return [link("f_001", "Sign out", "main", "#logout")]


def inspection(inspection_id, path, findings, session_id=SES, status="complete") -> Inspection:
    return Inspection(
        inspection_id=inspection_id,
        session_id=session_id,
        requested_url=f"{SITE}/{path}",
        final_url=f"{SITE}/{path}",
        captured_at=utc_now(),
        status=status,
        findings=findings,
    )


def put(item: Inspection) -> Inspection:
    store.write_once(f"inspections/{item.inspection_id}/inspection.json", item)
    return item


# ---------------------------------------------------------------- the code built from the original


def login(finding_id):
    return {"inspection_id": OLD_LOGIN, "finding_id": finding_id}


SUCCESS_LINK = {"inspection_id": OLD_SUCCESS, "finding_id": "f_001"}


def demo_plan() -> TestPlanContent:
    return TestPlanContent.model_validate(
        {
            "inspection_id": OLD_LOGIN,
            "more_inspection_ids": [OLD_SUCCESS],
            "cases": [
                {
                    "tc_id": "tc_1",
                    "title": "Forgot password link",
                    "steps": [{"action": "goto", "value": f"{SITE}/original/login.html"}],
                    "expected": [{"target": login("f_005"), "check": "visible", "basis": "observed"}],
                },
                {
                    "tc_id": "tc_2",
                    "title": "Sign in and out",
                    "steps": [
                        {"action": "fill", "target": login("f_001"), "value": "student"},
                        {"action": "fill", "target": login("f_002"), "value": "Password123"},
                        {"action": "check", "target": login("f_003")},
                        {"action": "click", "target": login("f_004")},
                        {"action": "click", "target": SUCCESS_LINK},
                    ],
                    "expected": [
                        {"check": "url_contains", "value": "/original/login.html", "basis": "tester_confirmed"},
                        # still part of the new address, so not flagged
                        {"check": "url_contains", "value": "login.html", "basis": "tester_confirmed"},
                    ],
                },
                {
                    "tc_id": "tc_3",
                    "title": "Username is kept",
                    "steps": [{"action": "fill", "target": login("f_001"), "value": "x"}],
                    "expected": [{"target": login("f_001"), "check": "value_equals", "value": "x"}],
                },
            ],
        }
    )


def demo_code() -> tuple[TestCodeContent, list[Inspection]]:
    sources = [
        put(inspection(OLD_LOGIN, "original/login.html", old_login())),
        put(inspection(OLD_SUCCESS, "original/success.html", old_success())),
    ]
    content = build.build(TP, 1, demo_plan(), sources[0], more=sources[1:])
    store.append_version("test_code", CODE, content, session_id=SES, created_by="codegen")
    return content, sources


def demo_rescans() -> list[Inspection]:
    return [
        put(inspection(NEW_LOGIN, "modified/login.html", new_login())),
        put(inspection(NEW_SUCCESS, "modified/success.html", new_success())),
    ]


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def body(pages=((OLD_LOGIN, NEW_LOGIN), (OLD_SUCCESS, NEW_SUCCESS)), code_id=CODE, version=1) -> dict:
    return {
        "code_id": code_id,
        "version": version,
        "pages": [{"source_inspection_id": s, "inspection_id": n} for s, n in pages],
    }


def members_by_finding(repair: RepairContent) -> dict:
    return {(m.old_finding.inspection_id, m.old_finding.finding_id): m for m in repair.members}


def refs(candidates) -> list[tuple[str, str]]:
    return [(c.finding.inspection_id, c.finding.finding_id) for c in candidates]


# ---------------------------------------------------------------- the demo pages


def test_demo_pages(client):
    content, sources = demo_code()
    demo_rescans()
    before = {i: store.read_bytes(f"inspections/{i}/inspection.json") for i in (OLD_LOGIN, NEW_LOGIN)}

    response = client.post(f"{API}/rescans", json=body())
    assert response.status_code == 201, response.text
    data = response.json()
    assert (data["version"], data["versions"], data["session_id"], data["created_by"]) == (1, [1], SES, "maintenance")
    repair = RepairContent.model_validate(data["content"])
    assert (repair.code_id, repair.code_version) == (CODE, 1)

    members = members_by_finding(repair)
    assert {k: m.status for k, m in members.items()} == {
        (OLD_LOGIN, "f_001"): "unchanged",
        (OLD_LOGIN, "f_002"): "unchanged",
        (OLD_LOGIN, "f_003"): "ambiguous",
        (OLD_LOGIN, "f_004"): "changed",
        (OLD_LOGIN, "f_005"): "missing",
        (OLD_SUCCESS, "f_001"): "changed",
    }

    remember = members[(OLD_LOGIN, "f_003")]
    assert sorted(refs(remember.candidates)) == [(NEW_LOGIN, "f_003"), (NEW_LOGIN, "f_004")]
    assert remember.chosen is None
    assert [c.score for c in remember.candidates] == sorted((c.score for c in remember.candidates), reverse=True)
    assert {d.field for d in remember.candidates[0].differences} == {"accessible_name", "label", "id"}

    sign_in = members[(OLD_LOGIN, "f_004")]
    assert sign_in.chosen.finding.finding_id == "f_005"
    assert sign_in.chosen.locator.expr == 'page.get_by_role("button", name="Log in", exact=True)'
    assert sign_in.old_locator.expr == 'page.get_by_role("button", name="Sign in", exact=True)'
    assert [(d.field, d.old, d.new) for d in sign_in.candidates[0].differences] == [
        ("accessible_name", "Sign in", "Log in"),
        ("data_testid", "login-submit", "signin-submit"),
    ]
    assert members[(OLD_SUCCESS, "f_001")].chosen.locator.args["name"] == "Sign out"
    forgot = members[(OLD_LOGIN, "f_005")]
    assert (forgot.candidates, forgot.chosen) == ([], None)

    # each member only sees its own page's new Inspection
    for (source_id, _), member in members.items():
        own = NEW_LOGIN if source_id == OLD_LOGIN else NEW_SUCCESS
        assert {i for i, _ in refs(member.candidates)} <= {own}

    # affected: exactly the cases that use the member
    assert {k: m.affected for k, m in members.items()} == {
        (OLD_LOGIN, "f_001"): ["tc_2", "tc_3"],
        (OLD_LOGIN, "f_002"): ["tc_2"],
        (OLD_LOGIN, "f_003"): ["tc_2"],
        (OLD_LOGIN, "f_004"): ["tc_2"],
        (OLD_LOGIN, "f_005"): ["tc_1"],
        (OLD_SUCCESS, "f_001"): ["tc_2"],
    }
    assert repair.new_elements == []
    assert [(f.tc_id, f.kind, f.value) for f in repair.flags] == [
        ("tc_1", "goto", f"{SITE}/original/login.html"),
        ("tc_2", "url_contains", "/original/login.html"),
    ]
    assert [(p.source_inspection_id, p.inspection_id) for p in repair.pages] == [
        (OLD_LOGIN, NEW_LOGIN),
        (OLD_SUCCESS, NEW_SUCCESS),
    ]
    # nothing else changed
    assert store.list_versions("test_code", CODE) == [1]
    assert before == {i: store.read_bytes(f"inspections/{i}/inspection.json") for i in before}


def test_identical_rescans(client):
    demo_code()
    put(inspection(NEW_LOGIN, "original/login.html", old_login()))
    put(inspection(NEW_SUCCESS, "original/success.html", old_success()))

    response = client.post(f"{API}/rescans", json=body())

    assert response.status_code == 201, response.text
    repair = RepairContent.model_validate(response.json()["content"])
    assert {m.status for m in repair.members} == {MemberStatus.unchanged}
    assert repair.flags == []
    assert repair.new_elements == []


def test_comparing_again_appends_and_reads(client):
    demo_code()
    demo_rescans()
    first = client.post(f"{API}/rescans", json=body()).json()
    second = client.post(f"{API}/rescans", json=body()).json()
    rep_id = first["repair_id"]
    assert rep_id.startswith("rep_")
    assert (second["repair_id"], second["version"], second["versions"]) == (rep_id, 2, [1, 2])
    assert client.get(f"{API}/repairs/{rep_id}").json() == second
    assert client.get(f"{API}/repairs/{rep_id}?version=1").json()["version"] == 1
    listed = client.get(f"{API}/repairs", params={"code_id": CODE}).json()
    assert [(r["repair_id"], r["version"]) for r in listed] == [(rep_id, 2)]

    # another code version gets its own repair
    content = store.read_version("test_code", CODE).content
    store.append_version("test_code", CODE, content, session_id=SES, created_by="tester")
    other = client.post(f"{API}/rescans", json=body(version=2)).json()
    assert other["repair_id"] != rep_id and other["version"] == 1
    listed = client.get(f"{API}/repairs", params={"code_id": CODE}).json()
    assert [r["repair_id"] for r in listed] == sorted([rep_id, other["repair_id"]])


# ---------------------------------------------------------------- refusals


@pytest.mark.parametrize(
    "pages",
    [
        [(OLD_LOGIN, NEW_LOGIN)],
        [(OLD_LOGIN, NEW_LOGIN), ("ins_01JD0000000000000000000099", NEW_SUCCESS)],
        [(OLD_LOGIN, NEW_LOGIN), (OLD_SUCCESS, NEW_SUCCESS), ("ins_01JD0000000000000000000099", NEW_SUCCESS)],
        [(OLD_LOGIN, NEW_LOGIN), (OLD_SUCCESS, NEW_SUCCESS), (OLD_LOGIN, NEW_LOGIN)],
    ],
)
def test_pages_mismatch(client, pages):
    demo_code()
    demo_rescans()
    response = client.post(f"{API}/rescans", json=body(pages))
    assert (response.status_code, response.json()["error"]["code"]) == (422, "pages_mismatch")
    assert store.list_dir("artifacts/repair") == []


BAD = "ins_01JD0000000000000000000031"


@pytest.mark.parametrize(
    "bad",
    [
        {"session_id": OTHER_SES},
        {"status": "partial"},
        {"status": "login_required"},
        None,  # not stored
    ],
)
def test_bad_rescan(client, bad):
    demo_code()
    demo_rescans()
    if bad is not None:
        put(inspection(BAD, "modified/success.html", new_success(), **bad))
    response = client.post(f"{API}/rescans", json=body([(OLD_LOGIN, NEW_LOGIN), (OLD_SUCCESS, BAD)]))
    assert (response.status_code, response.json()["error"]["code"]) == (422, "bad_rescan")
    assert response.json()["error"]["details"] == {"inspection_id": BAD}
    assert store.list_dir("artifacts/repair") == []


def test_one_rescan_for_two_pages_is_refused(client):
    demo_code()
    demo_rescans()
    response = client.post(f"{API}/rescans", json=body([(OLD_LOGIN, NEW_LOGIN), (OLD_SUCCESS, NEW_LOGIN)]))
    assert (response.status_code, response.json()["error"]["code"]) == (422, "bad_rescan")


def test_unknown_things_are_404(client):
    demo_code()
    demo_rescans()
    unknown = "code_01JD0000000000000000000099"
    for response in (
        client.post(f"{API}/rescans", json=body(code_id=unknown)),
        client.post(f"{API}/rescans", json=body(version=2)),
        client.get(f"{API}/repairs", params={"code_id": unknown}),
        client.get(f"{API}/repairs/rep_01JD0000000000000000000099"),
        client.get(f"{API}/repairs/nonsense"),
    ):
        assert response.status_code == 404, response.text
    rep_id = client.post(f"{API}/rescans", json=body()).json()["repair_id"]
    assert client.get(f"{API}/repairs/{rep_id}?version=2").status_code == 404


# ---------------------------------------------------------------- statuses (compare() on its own)


def run(sources, rescans, margin=0.1, threshold=0.6) -> dict:
    content = build.build(TP, 1, demo_plan(), sources[0], more=sources[1:])
    repair = compare(CODE, 1, content, sources, rescans, margin=margin, threshold=threshold)
    return members_by_finding(repair)


def pair(login_findings, success_findings=None, login_old=None):
    sources = [
        inspection(OLD_LOGIN, "original/login.html", login_old or old_login()),
        inspection(OLD_SUCCESS, "original/success.html", old_success()),
    ]
    rescans = [
        inspection(NEW_LOGIN, "modified/login.html", login_findings),
        inspection(NEW_SUCCESS, "modified/success.html", success_findings or new_success()),
    ]
    return sources, rescans


def test_threshold_edge():
    sources, rescans = pair(new_login())
    best = run(sources, rescans)[(OLD_LOGIN, "f_004")].candidates[0].score
    assert 0.6 < best < 1
    assert run(sources, rescans, threshold=best)[(OLD_LOGIN, "f_004")].status == "changed"
    below = run(sources, rescans, threshold=best + 0.0001)[(OLD_LOGIN, "f_004")]
    assert (below.status, below.chosen) == ("ambiguous", None)
    assert len(below.candidates) == 1


def test_margin_edge():
    sources, rescans = pair(new_login())
    first, second = run(sources, rescans)[(OLD_LOGIN, "f_003")].candidates
    gap = round(first.score - second.score, 4)
    assert 0 < gap < 0.1
    within = run(sources, rescans, margin=gap, threshold=0.1)[(OLD_LOGIN, "f_003")]
    assert (within.status, within.chosen) == ("ambiguous", None)
    clear = run(sources, rescans, margin=gap - 0.0001, threshold=0.1)[(OLD_LOGIN, "f_003")]
    assert clear.status == "changed"
    assert clear.chosen.finding == first.finding


def test_the_configured_threshold_is_used(client, monkeypatch):
    monkeypatch.setenv("TPT__MATCHING__THRESHOLD", "0.99")
    get_config.cache_clear()  # the app has already read the config
    demo_code()
    demo_rescans()
    repair = RepairContent.model_validate(client.post(f"{API}/rescans", json=body()).json()["content"])
    assert members_by_finding(repair)[(OLD_LOGIN, "f_004")].status == "ambiguous"


def test_two_members_claiming_one_element():
    old = old_login()
    old.append(button("f_006", "Log in now", "signin-submit"))
    plan = demo_plan().model_dump(mode="json")
    plan["cases"][2]["steps"].append({"action": "click", "target": login("f_006")})
    sources, rescans = pair(new_login(), login_old=old)
    content = build.build(TP, 1, TestPlanContent.model_validate(plan), sources[0], more=sources[1:])
    members = members_by_finding(compare(CODE, 1, content, sources, rescans, margin=0.1, threshold=0.6))
    for finding_id in ("f_004", "f_006"):
        member = members[(OLD_LOGIN, finding_id)]
        assert (member.status, member.chosen) == ("ambiguous", None)
        assert member.candidates[0].finding.finding_id == "f_005"


def test_no_unique_locator_is_ambiguous():
    sources, rescans = pair(new_login(), [link("f_001", "Sign out", "main", "#logout")])
    for locator in rescans[1].findings[0].locators:
        locator.match_count = 2
    member = run(sources, rescans)[(OLD_SUCCESS, "f_001")]
    assert (member.status, member.chosen) == ("ambiguous", None)
    assert member.candidates[0].locator is None


def test_a_kept_locator_is_unchanged_even_when_not_the_best():
    sources, rescans = pair(new_login())
    content = build.build(TP, 1, demo_plan(), sources[0], more=sources[1:])
    member = next(m for m in content.page_objects[0].members if m.finding.finding_id == "f_004")
    member.strategy, member.args = LocatorStrategy.css, {"selector": "#login-btn"}
    repair = compare(CODE, 1, content, sources, rescans, margin=0.1, threshold=0.6)
    found = members_by_finding(repair)[(OLD_LOGIN, "f_004")]
    assert found.status == "unchanged"
    assert found.chosen.locator.args == {"selector": "#login-btn"}


def test_new_elements_are_those_no_member_considered():
    extra = element("f_006", "select", [by_label("Language")], role="combobox", name="Language")
    sources, rescans = pair([*new_login(), extra])
    content = build.build(TP, 1, demo_plan(), sources[0], more=sources[1:])
    repair = compare(CODE, 1, content, sources, rescans, margin=0.1, threshold=0.6)
    assert [(r.inspection_id, r.finding_id) for r in repair.new_elements] == [(NEW_LOGIN, "f_006")]


# ---------------------------------------------------------------- the scoring function


def fp(data) -> Finding:
    return Finding.model_validate(data)


def test_score():
    old = fp(button("f_001", "Sign in", "login-submit"))
    assert matching.score(old.fingerprint, old.fingerprint) == 1.0
    bare = fp(element("f_001", "a", [], role="link", container=None))
    assert matching.score(bare.fingerprint, bare.fingerprint) == 0.0  # nothing to compare
    named = fp(element("f_001", "a", [], role="link", name="Help", container=None))
    with_id = fp(element("f_002", "a", [], role="link", name="help", id="h", container=None))
    # the id is only on one side, so it counts against the match
    assert matching.score(named.fingerprint, with_id.fingerprint) == round(0.25 / 0.45, 4)


def test_same_kind():
    assert matching.same_kind(fp(password()), fp(password()))
    assert not matching.same_kind(fp(password()), fp(username()))
    assert not matching.same_kind(fp(password()), fp(element("f_009", "input", [], type="date")))
    assert matching.same_kind(fp(username()), fp(element("f_009", "textarea", [], role="textbox")))


# ---------------------------------------------------------------- answers (Story 8.4)

REMEMBER = "LoginPage.remember_me_checkbox"


def answer(client, rep_id, member, choice, if_match):
    headers = {} if if_match is None else {"If-Match": str(if_match)}
    return client.post(f"{API}/repairs/{rep_id}/answers", json={"member": member, "choice": choice}, headers=headers)


def new_ref(finding_id, inspection_id=NEW_LOGIN):
    return {"inspection_id": inspection_id, "finding_id": finding_id}


def demo_repair(client) -> dict:
    demo_code()
    demo_rescans()
    response = client.post(f"{API}/rescans", json=body())
    assert response.status_code == 201, response.text
    return response.json()


def member_named(data, key) -> dict:
    return next(m for m in data["content"]["members"] if f"{m['page']}.{m['name']}" == key)


def test_unanswered_ambiguous_member_is_listed_as_still_affected(client):
    data = demo_repair(client)
    remember = next(m for m in data["content"]["members"] if m["old_finding"] == login("f_003"))
    assert f"{remember['page']}.{remember['name']}" == REMEMBER  # the name the tests use
    assert remember["status"] == "ambiguous" and remember["answer"] is None  # nothing preselected
    forgot = next(m for m in data["content"]["members"] if m["old_finding"] == login("f_005"))
    assert data["unrepaired"] == [  # member order
        {"member": f"{forgot['page']}.{forgot['name']}", "status": "missing", "answer": None, "affected": ["tc_1"]},
        {"member": REMEMBER, "status": "ambiguous", "answer": None, "affected": ["tc_2"]},
    ]


def test_pick_a_candidate(client):
    data = demo_repair(client)
    rep_id = data["repair_id"]
    before = member_named(data, REMEMBER)

    response = answer(client, rep_id, REMEMBER, new_ref("f_004"), 1)

    assert response.status_code == 201, response.text
    new = response.json()
    assert (new["version"], new["versions"], new["created_by"]) == (2, [1, 2], "tester")
    assert {"kind": "repair", "id": rep_id, "version": 1} in new["derived_from"]
    remember = member_named(new, REMEMBER)
    assert remember["answer"] == {
        "choice": new_ref("f_004"),
        "locator": {
            "strategy": "role",
            "args": {"role": "checkbox", "name": "Remember me for 30 days", "exact": True},
            "expr": 'page.get_by_role("checkbox", name="Remember me for 30 days", exact=True)',
        },
    }
    # status, candidates, scores and chosen are untouched; the answer sits beside them
    assert {k: v for k, v in remember.items() if k != "answer"} == {k: v for k, v in before.items() if k != "answer"}
    assert REMEMBER not in [u["member"] for u in new["unrepaired"]]
    repair = RepairContent.model_validate(new["content"])
    resolved = next(m for m in repair.members if m.name == remember["name"]).resolution()
    assert resolved.finding.finding_id == "f_004"
    # version 1 is still there, unanswered
    assert member_named(client.get(f"{API}/repairs/{rep_id}?version=1").json(), REMEMBER)["answer"] is None
    assert client.get(f"{API}/repairs/{rep_id}").json() == new


@pytest.mark.parametrize("choice", ["none", "skip"])
def test_none_or_skip_leaves_it_unrepaired(client, choice):
    rep_id = demo_repair(client)["repair_id"]
    response = answer(client, rep_id, "remember_me_checkbox", choice, 1)  # the bare name works too
    assert response.status_code == 201, response.text
    data = response.json()
    assert member_named(data, REMEMBER)["answer"] == {"choice": choice, "locator": None}
    assert member_named(data, REMEMBER)["status"] == "ambiguous"
    listed = {u["member"]: u for u in data["unrepaired"]}
    assert listed[REMEMBER] == {"member": REMEMBER, "status": "ambiguous", "answer": choice, "affected": ["tc_2"]}


def test_an_answer_can_be_changed(client):
    rep_id = demo_repair(client)["repair_id"]
    assert answer(client, rep_id, REMEMBER, new_ref("f_003"), 1).status_code == 201
    assert answer(client, rep_id, REMEMBER, "none", 2).status_code == 201
    third = answer(client, rep_id, REMEMBER, new_ref("f_004"), 3)
    assert third.status_code == 201
    assert member_named(third.json(), REMEMBER)["answer"]["choice"] == new_ref("f_004")
    assert store.list_versions("repair", rep_id) == [1, 2, 3, 4]


def test_changed_member_answered_none(client):
    data = demo_repair(client)
    rep_id = data["repair_id"]
    sign_in = next(m for m in data["content"]["members"] if m["old_finding"] == login("f_004"))
    key = f"{sign_in['page']}.{sign_in['name']}"
    assert key not in [u["member"] for u in data["unrepaired"]]

    response = answer(client, rep_id, key, "none", 1)

    assert response.status_code == 201, response.text
    member = member_named(response.json(), key)
    assert (member["status"], member["chosen"]) == ("changed", sign_in["chosen"])
    assert {u["member"]: u["affected"] for u in response.json()["unrepaired"]}[key] == ["tc_2"]
    # its matched candidate takes it back; skip or another element is refused
    assert answer(client, rep_id, key, "skip", 2).json()["error"]["code"] == "bad_choice"
    back = answer(client, rep_id, key, sign_in["chosen"]["finding"], 2)
    assert back.status_code == 201
    assert key not in [u["member"] for u in back.json()["unrepaired"]]


def test_same_answer_again_stores_nothing(client):
    rep_id = demo_repair(client)["repair_id"]
    first = answer(client, rep_id, REMEMBER, new_ref("f_003"), 1)
    again = answer(client, rep_id, REMEMBER, new_ref("f_003"), 2)
    assert again.status_code == 200
    assert again.json() == first.json()
    assert store.list_versions("repair", rep_id) == [1, 2]


@pytest.mark.parametrize(
    ("member", "choice", "status", "code"),
    [
        (REMEMBER, new_ref("f_005"), 422, "bad_choice"),  # on the page, but not a candidate
        (REMEMBER, new_ref("f_003", NEW_SUCCESS), 422, "bad_choice"),  # same finding_id, other Inspection
        (REMEMBER, new_ref("f_003", OLD_LOGIN), 422, "bad_choice"),  # the old element
        ("LoginPage.username_input", "none", 422, "bad_choice"),  # unchanged takes no answer
        ("LoginPage.forgot_password_link", "none", 422, "bad_choice"),  # missing takes no answer
        ("LoginPage.nothing", "none", 404, "member_not_found"),
    ],
)
def test_refused_answers_store_nothing(client, member, choice, status, code):
    data = demo_repair(client)
    keys = {f"{m['page']}.{m['name']}" for m in data["content"]["members"]}
    assert member in keys or code == "member_not_found", keys
    response = answer(client, data["repair_id"], member, choice, 1)
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    assert store.list_versions("repair", data["repair_id"]) == [1]


def test_a_candidate_without_a_unique_locator_cant_be_chosen(client):
    demo_code()
    findings = new_login()
    for locator in findings[3]["locators"]:  # "Remember me for 30 days"
        locator["match_count"] = 2
    put(inspection(NEW_LOGIN, "modified/login.html", findings))
    put(inspection(NEW_SUCCESS, "modified/success.html", new_success()))
    data = client.post(f"{API}/rescans", json=body()).json()
    remember = member_named(data, REMEMBER)
    assert remember["status"] == "ambiguous"
    assert next(c for c in remember["candidates"] if c["finding"] == new_ref("f_004"))["locator"] is None
    response = answer(client, data["repair_id"], REMEMBER, new_ref("f_004"), 1)
    assert (response.status_code, response.json()["error"]["code"]) == (422, "bad_choice")
    assert answer(client, data["repair_id"], REMEMBER, new_ref("f_003"), 1).status_code == 201


def test_stale_if_match_is_a_conflict(client):
    rep_id = demo_repair(client)["repair_id"]
    assert answer(client, rep_id, REMEMBER, new_ref("f_003"), 1).status_code == 201
    other_tab = answer(client, rep_id, REMEMBER, "none", 1)
    assert (other_tab.status_code, other_tab.json()["error"]["code"]) == (409, "version_conflict")
    assert other_tab.json()["error"]["details"] == {"latest_version": 2}
    assert store.list_versions("repair", rep_id) == [1, 2]


def test_if_match_is_required(client):
    rep_id = demo_repair(client)["repair_id"]
    assert answer(client, rep_id, REMEMBER, "none", None).status_code == 428
    assert answer(client, rep_id, REMEMBER, "none", "abc").status_code == 400
    assert answer(client, "rep_01JD0000000000000000000099", REMEMBER, "none", 1).status_code == 404
    assert store.list_versions("repair", rep_id) == [1]


def with_crops(inspection_id, findings, *finding_ids):
    for f in findings:
        if f["finding_id"] in finding_ids:
            f["crop"] = f"inspections/{inspection_id}/crops/{f['finding_id']}.png"
            target = store.resolve(f["crop"])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(f"png {inspection_id} {f['finding_id']}".encode())
    return findings


def test_candidates_and_the_old_element_have_crops(client):
    sources = [
        put(inspection(OLD_LOGIN, "original/login.html", with_crops(OLD_LOGIN, old_login(), "f_003"))),
        put(inspection(OLD_SUCCESS, "original/success.html", old_success())),
    ]
    content = build.build(TP, 1, demo_plan(), sources[0], more=sources[1:])
    store.append_version("test_code", CODE, content, session_id=SES, created_by="codegen")
    put(inspection(NEW_LOGIN, "modified/login.html", with_crops(NEW_LOGIN, new_login(), "f_003", "f_004")))
    put(inspection(NEW_SUCCESS, "modified/success.html", new_success()))

    remember = member_named(client.post(f"{API}/rescans", json=body()).json(), REMEMBER)

    refs = [remember["old_finding"], *(c["finding"] for c in remember["candidates"])]
    assert len(refs) == 3
    for ref in refs:
        response = client.get(f"/api/v1/inspection/{ref['inspection_id']}/crops/{ref['finding_id']}")
        assert response.status_code == 200, ref
        assert response.content == f"png {ref['inspection_id']} {ref['finding_id']}".encode()
