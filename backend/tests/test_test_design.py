"""Story 5.1: grounded test plan draft, stored as version 1 (fake model_client.call).

Sample page (tests/samples.py): f_001 password input (visible, required, id=pw),
f_002 "Sign in" button (hidden), f_003 email input (visible, placeholder).
"""

import json
import threading

import pytest
from contracts import (
    Basis,
    CheckKind,
    ExpectedResult,
    FindingRef,
    Precondition,
    StepAction,
    TestCase,
    TestPlanContent,
    TestStep,
    VersionRef,
    new_id,
    parse_event,
)
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app
from app.utils import agent_loop, context, gates, model_client, store
from app.utils.code_render import unrenderable
from app.v1.test_design import plan
from app.v1.test_design.schemas import DraftCheck, DraftPrecondition
from tests.codegen_samples import codegen_inspection, full_plan
from tests.samples import sample_inspection
from tests.test_assistant import INS, FakeModel, Ses, ref


@pytest.fixture
def fake(monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(model_client, "call", model.call)
    return model


@pytest.fixture
def client(fake):
    with TestClient(app) as c:
        yield c


ALL = [ref("f_001"), ref("f_002"), ref("f_003")]
GOAL = "test login with a wrong password"


def case(title="Login fails with a wrong password", steps=None, expected=None, preconditions=None, refs=None):
    return {
        "title": title,
        "text": "A wrong password must not log the user in.",
        "refs": refs if refs is not None else ["f_001", "f_002", "f_003"],
        "preconditions": preconditions
        if preconditions is not None
        else [
            {"description": "An account exists for test@example.com"},
            {"description": "The Email field is shown", "finding_id": "f_003", "check": "visible"},
        ],
        "steps": steps
        if steps is not None
        else [
            {"action": "fill", "finding_id": "f_003", "value": "test@example.com"},
            {"action": "fill", "finding_id": "f_001", "value": "wrong-password"},
            {"action": "click", "finding_id": "f_002"},
        ],
        "expected": expected
        if expected is not None
        else [
            {"description": "error message", "check": "text_contains", "value": "Invalid"},
            {"finding_id": "f_001", "check": "attribute_equals", "attribute": "required", "value": ""},
        ],
    }


def _complete(case: dict) -> dict:
    """The model schema requires every field (nullable ones as null); fill what a test left out."""
    for step in case["steps"]:
        step.setdefault("finding_id", None)
        step.setdefault("value", None)
    for item in case["expected"]:
        item.setdefault("description", "result")
        for key in ("finding_id", "attribute", "value"):
            item.setdefault(key, None)
    for item in case["preconditions"]:
        for key in ("finding_id", "check", "attribute", "value"):
            item.setdefault(key, None)
    return case


def answer(*cases) -> str:
    return json.dumps({"cases": [_complete(c) for c in cases]})


def dc(**kw) -> DraftCheck:
    return DraftCheck(**{"description": "result", "finding_id": None, "attribute": None, "value": None, **kw})


def dp(**kw) -> DraftPrecondition:
    return DraftPrecondition(**{"finding_id": None, "check": None, "attribute": None, "value": None, **kw})


def ready_session(client, goal=GOAL, refs=ALL) -> Ses:
    s = Ses(client)
    s.put("scope", {"inspection_id": INS, "refs": refs})
    s.put("goal", {"text": goal})
    return s


def run_plan(client, session_id):
    r = client.post("/api/v1/test_design/plans", json={"session_id": session_id})
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    with client.stream("GET", f"/api/v1/test_design/events/{job_id}") as stream:
        return [parse_event(line[5:].strip()) for line in stream.iter_lines() if line.startswith("data:")]


# ---------------------------------------------------------------- contract shapes


def fref(finding_id="f_001", inspection_id=INS) -> FindingRef:
    return FindingRef(inspection_id=inspection_id, finding_id=finding_id)


@pytest.mark.parametrize(
    "build",
    [
        lambda: TestStep(action="goto", target=fref(), value="http://x"),  # goto has no target
        lambda: TestStep(action="click"),  # click needs a target
        lambda: TestStep(action="fill", target=fref()),  # fill needs a value
        lambda: ExpectedResult(target=fref(), check="attribute_equals", value=""),  # no attribute name
        lambda: ExpectedResult(description="error", check="checked"),  # checked needs a target
        lambda: ExpectedResult(target=fref(), check="url_contains", value="/x"),  # url has no target
        lambda: ExpectedResult(check="visible"),  # no target and no description
        lambda: ExpectedResult(target=fref(), description="x"),  # expected result without a check
        lambda: Precondition(target=fref(), description="x"),  # a target needs a check
    ],
)
def test_contract_rejects_bad_shapes(build):
    with pytest.raises(ValidationError):
        build()


def test_plan_content_rules():
    steps = [{"action": "click", "target": fref().model_dump()}]
    expected = [{"description": "error", "check": "visible"}]
    good = {"tc_id": "tc_1", "title": "t", "steps": steps, "expected": expected}
    TestPlanContent(inspection_id=INS, cases=[good])
    with pytest.raises(ValidationError, match="unique"):
        TestPlanContent(inspection_id=INS, cases=[good, good])
    with pytest.raises(ValidationError, match="another Inspection"):
        TestPlanContent(inspection_id="ins_other", cases=[good])
    with pytest.raises(ValidationError):  # a case needs a step and an expected result
        TestPlanContent(inspection_id=INS, cases=[{**good, "steps": []}])


# ---------------------------------------------------------------- deterministic rules


def test_action_must_fit_the_element():
    findings = {f.finding_id: f for f in sample_inspection(INS, "ses_x").findings}
    assert plan.action_problem(StepAction.fill, findings["f_001"]) is None  # password field
    assert "text field" in plan.action_problem(StepAction.fill, findings["f_002"])  # button
    assert "<select>" in plan.action_problem(StepAction.select, findings["f_003"])
    assert "checkbox" in plan.action_problem(StepAction.check, findings["f_003"])
    assert plan.action_problem(StepAction.click, findings["f_002"]) is None
    assert "checkbox" in plan.check_problem(CheckKind.checked, findings["f_001"])


@pytest.mark.parametrize(
    ("item", "basis"),
    [
        (dc(finding_id="f_001", check="attribute_equals", attribute="required", value=""), Basis.observed),
        (dc(finding_id="f_001", check="attribute_equals", attribute="id", value="password"), Basis.assumption),
        (dc(finding_id="f_003", check="visible"), Basis.observed),
        (dc(finding_id="f_002", check="visible"), Basis.assumption),  # hidden at capture time
        (dc(finding_id="f_002", check="hidden"), Basis.observed),
        (dc(finding_id="f_001", check="enabled"), Basis.observed),
        (dc(finding_id="f_003", check="value_equals", value=""), Basis.observed),
        (dc(description="error message", check="text_contains", value="Invalid"), Basis.assumption),
        (dc(check="url_contains", value="/login"), Basis.assumption),  # navigation after the steps
    ],
)
def test_expected_basis_is_decided_by_code(item, basis):
    findings = {f.finding_id: f for f in sample_inspection(INS, "ses_x").findings}
    assert plan.expected_basis(item, findings) is basis


@pytest.mark.parametrize(
    ("item", "basis"),
    [
        (dp(description="An account exists"), Basis.assumption),  # free text
        (dp(description="Email is shown", finding_id="f_003", check="visible"), Basis.observed),
        (dp(description="On the login page", check="url_contains", value="/login"), Basis.observed),
        (dp(description="On the admin page", check="url_contains", value="/admin"), Basis.assumption),
    ],
)
def test_precondition_basis(item, basis):
    inspection = sample_inspection(INS, "ses_x")
    findings = {f.finding_id: f for f in inspection.findings}
    assert plan.precondition_basis(item, findings, inspection.requested_url) is basis


# ---------------------------------------------------------------- API


def test_plan_is_generated_validated_and_stored_as_v1(client, fake):
    s = ready_session(client)
    fake.contents = [answer(case())]
    events = run_plan(client, s.id)
    assert [e.step for e in events] == ["building_prompt", "calling_model", "validating", "done"]
    done = events[-1]
    assert done.event == "job_done" and done.data.result_kind == "test_plan" and done.data.result_version == 1
    tp_id = done.data.result_id
    assert tp_id.startswith("tp_") and done.data.response_id == done.job_id

    stored = client.get(f"/api/v1/test_design/plans/{tp_id}").json()
    assert stored["version"] == 1 and stored["versions"] == [1] and stored["created_by"] == "assistant"
    assert stored["session_id"] == s.id
    assert stored["derived_from"] == [{"kind": "inspection", "id": INS, "version": 1}]
    content = stored["content"]
    assert content["inspection_id"] == INS and content["goal"] == GOAL
    tc = content["cases"][0]
    assert tc["tc_id"] == "tc_1" and tc["purpose"].startswith("A wrong password")
    assert [p["basis"] for p in tc["preconditions"]] == ["assumption", "observed"]
    assert [e["basis"] for e in tc["expected"]] == ["assumption", "observed"]
    assert tc["steps"][0] == {"action": "fill", "target": ref("f_003"), "value": "test@example.com"}

    # only the Scope, the goal and the page go to the model, as data blocks
    prompt = fake.messages[0][1]["content"]
    assert '<data name="findings">' in prompt and '<data name="testing_goal">' in prompt and "f_002" in prompt

    listed = client.get("/api/v1/test_design/plans", params={"session_id": s.id}).json()
    assert listed == [
        {
            "tp_id": tp_id,
            "latest_version": 1,
            "created_at": stored["created_at"],
            "inspection_id": INS,
            "goal": GOAL,
            "case_count": 1,
            "assumption_count": 2,
        }
    ]
    records = store.read_jsonl("usage/model_calls.jsonl")
    assert [(r["feature"], r["validation_outcome"]) for r in records] == [("test_design", "passed")]


def test_scope_only_and_fit_errors_are_retried_then_withheld(client, fake):
    s = ready_session(client, refs=[ref("f_001"), ref("f_003")])  # the Sign in button is not in the Scope
    bad = case(  # select on a text field, and a click on f_002, which is outside the Scope
        title="Select the email",
        steps=[{"action": "select", "finding_id": "f_003", "value": "x"}, {"action": "click", "finding_id": "f_002"}],
    )
    good = case(
        title="Password is required",
        refs=["f_001"],
        preconditions=[],
        steps=[{"action": "fill", "finding_id": "f_001", "value": ""}],
        expected=[{"finding_id": "f_001", "check": "attribute_equals", "attribute": "required", "value": ""}],
    )
    fake.contents = [answer(bad, good)] * 3
    events = run_plan(client, s.id)
    assert "retry_2" in [e.step for e in events] and events[-1].event == "job_done"
    feedback = fake.messages[1][-1]["content"]
    assert "select needs a <select>; f_003 (input type=email) is not one" in feedback
    assert "f_002 is not in the Scope" in feedback

    stored = client.get(f"/api/v1/test_design/plans/{events[-1].data.result_id}").json()
    assert [c["title"] for c in stored["content"]["cases"]] == ["Password is required"]
    response = client.get(
        f"/api/v1/assistant/responses/{events[-1].data.response_id}", params={"session_id": s.id}
    ).json()
    assert response["mode"] == "test_plan" and response["validation"]["outcome"] == "blocked"
    assert response["withheld_notice"].startswith("1 claim(s) were withheld")
    outcomes = [r["validation_outcome"] for r in store.read_jsonl("usage/model_calls.jsonl")]
    assert outcomes == ["failed_retried", "failed_retried", "blocked"]


def test_no_valid_case_stores_nothing(client, fake):
    s = ready_session(client)
    fake.contents = [answer(case(steps=[{"action": "fill", "finding_id": "f_002", "value": "x"}]))] * 3
    events = run_plan(client, s.id)
    assert events[-1].event == "job_failed" and events[-1].data.error.code == "no_valid_cases"
    assert events[-1].data.error.details["response_id"] == events[-1].job_id
    assert client.get("/api/v1/test_design/plans", params={"session_id": s.id}).json() == []


def test_press_needs_a_key_name():
    assert plan.is_key("Enter") and plan.is_key("Control+A") and plan.is_key("a")
    assert not plan.is_key("Free") and not plan.is_key(None) and not plan.is_key("")


def test_free_text_precondition_drops_a_stray_target(client, fake):
    s = ready_session(client)
    pre = [{"description": "User is on the sign-up page", "finding_id": "f_001"}]  # target without a check
    fake.contents = [answer(case(preconditions=pre))]
    events = run_plan(client, s.id)
    stored = client.get(f"/api/v1/test_design/plans/{events[-1].data.result_id}").json()
    precondition = stored["content"]["cases"][0]["preconditions"][0]
    assert precondition["target"] is None and precondition["basis"] == "assumption"


def test_attribute_is_kept_only_for_attribute_equals(client, fake):
    s = ready_session(client)
    expected = [{"finding_id": "f_003", "check": "visible", "attribute": "class"}]  # stray attribute
    fake.contents = [answer(case(expected=expected))]
    stored = client.get(f"/api/v1/test_design/plans/{run_plan(client, s.id)[-1].data.result_id}").json()
    assert stored["content"]["cases"][0]["expected"][0]["attribute"] is None


def test_contract_shape_errors_are_fed_back(client, fake):
    s = ready_session(client)
    goto_with_target = case(steps=[{"action": "goto", "finding_id": "f_001", "value": "http://x"}])
    fake.contents = [answer(goto_with_target), answer(case())]
    events = run_plan(client, s.id)
    assert events[-1].event == "job_done" and "goto has no target" in fake.messages[1][-1]["content"]


def test_vague_goal_needs_clarification_unless_skipped(client, fake):
    s = ready_session(client, goal="test this page")
    r = client.post("/api/v1/test_design/plans", json={"session_id": s.id})
    assert r.status_code == 409 and r.json()["error"]["code"] == "needs_clarification"
    assert fake.messages == []  # no model call

    fake.contents = [json.dumps({"questions": [{"text": "Which area: form#login?", "containers": ["form#login"]}]})]
    job = client.post("/api/v1/assistant/clarify", json={"session_id": s.id}).json()
    with client.stream("GET", f"/api/v1/assistant/events/{job['job_id']}") as stream:
        list(stream.iter_lines())
    turn = s.post("clarification", {"response_id": job["job_id"]})["clarification"][0]
    s.post(f"clarification/{turn['clr_id']}/skip")
    fake.contents = [answer(case())]
    assert run_plan(client, s.id)[-1].event == "job_done"


def test_guards_and_not_found(client):
    s = Ses(client)
    r = client.post("/api/v1/test_design/plans", json={"session_id": s.id})
    assert r.status_code == 409 and r.json()["error"]["code"] == "scope_empty"
    assert client.get("/api/v1/test_design/plans/tp_01JD0000000000000000000001").status_code == 404
    assert client.get("/api/v1/test_design/plans/nope").status_code == 404
    assert client.get("/api/v1/test_design/events/resp_01JD0000000000000000000001").status_code == 404


def test_specific_version_and_missing_version(client, fake):
    s = ready_session(client)
    fake.contents = [answer(case())]
    tp_id = run_plan(client, s.id)[-1].data.result_id
    assert client.get(f"/api/v1/test_design/plans/{tp_id}", params={"version": 1}).json()["version"] == 1
    r = client.get(f"/api/v1/test_design/plans/{tp_id}", params={"version": 2})
    assert r.status_code == 404 and r.json()["error"]["code"] == "version_not_found"


# ---------------------------------------------------------------- editing (Story 5.2)


def estep(action, finding_id=None, value=None):
    return {"action": action, "target": ref(finding_id) if finding_id else None, "value": value}


def echeck(finding_id=None, description=None, check=None, attribute=None, value=None, basis="assumption"):
    return {
        "target": ref(finding_id) if finding_id else None,
        "description": description,
        "check": check,
        "attribute": attribute,
        "value": value,
        "basis": basis,
    }


def edit_case(tc_id=None, title="Edited case", purpose="edited purpose", steps=None, expected=None, preconditions=None):
    return {
        "tc_id": tc_id,
        "title": title,
        "purpose": purpose,
        "preconditions": preconditions if preconditions is not None else [],
        "steps": steps if steps is not None else [estep("fill", "f_003", "x")],
        "expected": expected if expected is not None else [echeck(finding_id="f_003", check="visible")],
    }


def edit(client, tp_id, cases, if_match="1"):
    headers = {} if if_match is None else {"If-Match": if_match}
    return client.put(f"/api/v1/test_design/plans/{tp_id}", json={"cases": cases}, headers=headers)


def one_plan(client, fake) -> str:
    s = ready_session(client)
    fake.contents = [answer(case())]
    return run_plan(client, s.id)[-1].data.result_id


def test_edit_creates_new_version_with_tester_as_author(client, fake):
    tp_id = one_plan(client, fake)
    r = edit(client, tp_id, [edit_case(tc_id="tc_1", title="Edited: login fails with wrong password")])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["changed"] is True
    assert body["version"] == 2 and body["versions"] == [1, 2]
    assert body["created_by"] == "tester"
    assert body["derived_from"] == [
        {"kind": "test_plan", "id": tp_id, "version": 1},
        {"kind": "inspection", "id": INS, "version": 1},
    ]
    assert body["content"]["inspection_id"] == INS and body["content"]["goal"] == GOAL
    assert body["content"]["cases"][0]["title"] == "Edited: login fails with wrong password"

    # v1 is still readable, unchanged
    v1 = client.get(f"/api/v1/test_design/plans/{tp_id}", params={"version": 1}).json()
    assert v1["content"]["cases"][0]["title"] != "Edited: login fails with wrong password"


def test_edit_requires_if_match(client, fake):
    tp_id = one_plan(client, fake)
    r = edit(client, tp_id, [edit_case(tc_id="tc_1")], if_match=None)
    assert r.status_code == 428 and r.json()["error"]["code"] == "if_match_required"
    r = edit(client, tp_id, [edit_case(tc_id="tc_1")], if_match="abc")
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_if_match"
    # nothing was written
    assert client.get(f"/api/v1/test_design/plans/{tp_id}").json()["version"] == 1


def test_edit_stale_if_match_conflicts(client, fake):
    tp_id = one_plan(client, fake)
    assert edit(client, tp_id, [edit_case(tc_id="tc_1", title="first")]).status_code == 200
    r = edit(client, tp_id, [edit_case(tc_id="tc_1", title="second")])  # still If-Match: 1
    assert r.status_code == 409
    body = r.json()
    assert body["error"]["code"] == "version_conflict" and body["error"]["details"]["latest_version"] == 2
    # nothing else was written
    assert client.get(f"/api/v1/test_design/plans/{tp_id}").json()["version"] == 2


def test_edit_concurrent_same_base_only_one_succeeds(client, fake):
    tp_id = one_plan(client, fake)
    results: list = []

    def worker(title: str) -> None:
        results.append(edit(client, tp_id, [edit_case(tc_id="tc_1", title=title)]))

    threads = [threading.Thread(target=worker, args=(f"edit {i}",)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(r.status_code for r in results) == [200, 409]
    assert client.get(f"/api/v1/test_design/plans/{tp_id}").json()["version"] == 2


def test_edit_bad_action_target_rejected(client, fake):
    tp_id = one_plan(client, fake)
    bad = edit_case(tc_id="tc_1", steps=[estep("select", "f_003", "x")])  # select on a text field
    r = edit(client, tp_id, [bad])
    assert r.status_code == 422
    body = r.json()
    assert body["error"]["code"] == "invalid_plan"
    problems = body["error"]["details"]["problems"]
    assert problems[0]["tc_id"] == "tc_1" and problems[0]["path"] == "steps[0]"
    assert "select needs a <select>" in problems[0]["message"]
    assert client.get(f"/api/v1/test_design/plans/{tp_id}").json()["version"] == 1  # nothing written


def test_edit_unknown_tc_id_rejected(client, fake):
    tp_id = one_plan(client, fake)
    r = edit(client, tp_id, [edit_case(tc_id="tc_99")])
    assert r.status_code == 422
    problems = r.json()["error"]["details"]["problems"]
    assert problems == [{"tc_id": "tc_99", "path": "cases[0]", "message": "tc_99 is not a case of this plan"}]
    assert client.get(f"/api/v1/test_design/plans/{tp_id}").json()["version"] == 1


def test_edit_duplicate_tc_id_rejected(client, fake):
    tp_id = one_plan(client, fake)
    r = edit(client, tp_id, [edit_case(tc_id="tc_1", title="a"), edit_case(tc_id="tc_1", title="b")])
    assert r.status_code == 422
    problems = r.json()["error"]["details"]["problems"]
    assert any(p["message"] == "duplicate tc_id tc_1" for p in problems)
    assert client.get(f"/api/v1/test_design/plans/{tp_id}").json()["version"] == 1


def test_edit_false_observed_claim_rejected(client, fake):
    tp_id = one_plan(client, fake)
    bad = edit_case(
        tc_id="tc_1",
        expected=[echeck(finding_id="f_003", check="value_equals", value="bogus", basis="observed")],
    )
    r = edit(client, tp_id, [bad])
    assert r.status_code == 422
    problems = r.json()["error"]["details"]["problems"]
    assert problems[0]["path"] == "expected[0]" and problems[0]["message"] == "basis observed is set by code only"
    assert client.get(f"/api/v1/test_design/plans/{tp_id}").json()["version"] == 1


def test_edit_confirms_an_assumption_as_tester_confirmed(client, fake):
    tp_id = one_plan(client, fake)
    text = "Tester confirmed by hand: an account exists for test@example.com"
    good = edit_case(tc_id="tc_1", preconditions=[echeck(description=text, basis="tester_confirmed")])
    r = edit(client, tp_id, [good])
    assert r.status_code == 200, r.text
    precondition = r.json()["content"]["cases"][0]["preconditions"][0]
    assert precondition["basis"] == "tester_confirmed" and precondition["description"] == text


def test_edit_holds_now_wins_over_the_clients_basis_claim(client, fake):
    tp_id = one_plan(client, fake)
    # f_003 is visible at capture time (sample_inspection): holds_now proves it, overriding "assumption"
    good = edit_case(tc_id="tc_1", expected=[echeck(finding_id="f_003", check="visible", basis="assumption")])
    r = edit(client, tp_id, [good])
    assert r.status_code == 200, r.text
    assert r.json()["content"]["cases"][0]["expected"][0]["basis"] == "observed"


def test_edit_identical_content_is_a_noop(client, fake):
    tp_id = one_plan(client, fake)
    stored = client.get(f"/api/v1/test_design/plans/{tp_id}").json()
    r = edit(client, tp_id, stored["content"]["cases"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["changed"] is False and body["version"] == 1 and body["versions"] == [1]
    assert client.get(f"/api/v1/test_design/plans/{tp_id}").json()["version"] == 1


def test_edit_new_case_tc_id_never_reuses_a_deleted_one(client, fake):
    tp_id = one_plan(client, fake)  # v1 has tc_1
    r = edit(client, tp_id, [edit_case(tc_id=None, title="New case A")])  # drop tc_1, add a new case
    assert r.status_code == 200, r.text
    assert r.json()["content"]["cases"][0]["tc_id"] == "tc_2"

    keep = edit_case(tc_id="tc_2", title="Keep tc_2")
    new_one = edit_case(tc_id=None, title="New case B")
    r = edit(client, tp_id, [keep, new_one], if_match="2")
    assert r.status_code == 200, r.text
    ids = [c["tc_id"] for c in r.json()["content"]["cases"]]
    assert ids == ["tc_2", "tc_3"]  # never tc_1, even though it is no longer used


# ---------------------------------------------------------------- clarification (Story 5.3)
#
# one_plan()'s case() has two open assumptions in order: preconditions[0] ("An account exists
# for test@example.com", free text) then expected[0] ("error message", text_contains with no
# finding target). preconditions[1] and expected[1] are already basis observed.


def plan_question(text: str, refs=()) -> str:
    return json.dumps({"questions": [{"text": text, "refs": list(refs)}]})


def run_clarify(client, tp_id):
    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarify")
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    with client.stream("GET", f"/api/v1/test_design/events/{job_id}") as stream:
        return [parse_event(line[5:].strip()) for line in stream.iter_lines() if line.startswith("data:")]


def persist_turn(client, tp_id, response_id):
    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarification", json={"response_id": response_id})
    assert r.status_code == 200, r.text
    return r.json()


def test_clarify_targets_first_open_assumption_and_persists_turn(client, fake):
    tp_id = one_plan(client, fake)
    question_text = "Is it OK to assume the account test@example.com already exists?"
    fake.contents = [plan_question(question_text)]
    events = run_clarify(client, tp_id)
    assert [e.step for e in events] == ["building_prompt", "calling_model", "validating", "done"]
    done = events[-1]
    assert done.event == "job_done" and done.data.result_kind == "clarification"
    assert done.data.response_id == done.job_id

    # the prompt names the specific targeted item -- code's pick, not the model's
    prompt = fake.messages[-1][1]["content"]
    assert '"tc_id":"tc_1"' in prompt and '"path":"preconditions[0]"' in prompt

    turn = persist_turn(client, tp_id, done.data.response_id)
    assert turn["tc_id"] == "tc_1" and turn["path"] == "preconditions[0]"
    assert turn["question"] == question_text
    assert turn["answer"] is None and turn["skipped"] is False and turn["clr_id"].startswith("clr_")

    listed = client.get(f"/api/v1/test_design/plans/{tp_id}/clarification").json()
    assert listed == [turn]


def test_clarify_refuses_when_no_open_assumptions(client, fake):
    s = ready_session(client)
    fully_observed = case(
        preconditions=[{"description": "Email is shown", "finding_id": "f_003", "check": "visible"}],
        expected=[{"finding_id": "f_001", "check": "attribute_equals", "attribute": "required", "value": ""}],
    )
    fake.contents = [answer(fully_observed)]
    tp_id = run_plan(client, s.id)[-1].data.result_id
    calls_before = len(fake.messages)

    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarify")
    assert r.status_code == 409 and r.json()["error"]["code"] == "no_open_assumptions"
    assert len(fake.messages) == calls_before  # no model call


def test_answer_confirms_assumption_as_tester_confirmed_and_records_turn(client, fake):
    tp_id = one_plan(client, fake)
    fake.contents = [plan_question("Does the account already exist?")]
    response_id = run_clarify(client, tp_id)[-1].data.response_id
    turn = persist_turn(client, tp_id, response_id)

    text = "Yes, confirmed by hand: the account exists for test@example.com"
    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarification/{turn['clr_id']}/answer", json={"text": text})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["changed"] is True and body["version"] == 2
    precondition = body["content"]["cases"][0]["preconditions"][0]
    assert precondition["basis"] == "tester_confirmed"
    # only description takes the tester's wording; value/check are left as the model proposed them
    # (this precondition had none to begin with, so value stays None)
    assert precondition["description"] == text and precondition["value"] is None

    turns = client.get(f"/api/v1/test_design/plans/{tp_id}/clarification").json()
    stored_turn = next(t for t in turns if t["clr_id"] == turn["clr_id"])
    assert stored_turn["answer"] == text and stored_turn["answered_at"] is not None and not stored_turn["skipped"]


def test_answer_preserves_value_bearing_check_instead_of_overwriting_it():
    """Confirming a free-text assumption may safely take the tester's words as `value` (there's
    nothing else there), but a value-bearing check (text_contains, attribute_equals, ...) must
    keep its original value -- overwriting it with a sentence of prose would silently break the
    check's actual meaning. build_answer_edit must never touch value/check/attribute, only
    description."""
    content = TestPlanContent(
        inspection_id="ins_01JAAAAAAAAAAAAAAAAAAAAAAA",
        cases=[
            TestCase(
                tc_id="tc_1",
                title="t",
                steps=[TestStep(action=StepAction.goto, value="http://x")],
                expected=[
                    ExpectedResult(
                        description="error message",
                        check=CheckKind.text_contains,
                        value="Invalid",
                        basis=Basis.assumption,
                    ),
                ],
            )
        ],
    )
    edit = plan.build_answer_edit(content, "tc_1", "expected[0]", "Yes, it shows an error")
    item = edit.cases[0].expected[0]
    assert item.description == "Yes, it shows an error"
    assert item.value == "Invalid"  # untouched
    assert item.check == CheckKind.text_contains  # untouched
    assert item.basis == Basis.tester_confirmed


def test_answer_refused_when_item_no_longer_exists(client, fake):
    tp_id = one_plan(client, fake)
    fake.contents = [plan_question("Does the account already exist?")]
    response_id = run_clarify(client, tp_id)[-1].data.response_id
    turn = persist_turn(client, tp_id, response_id)

    # replace tc_1 entirely with a new case -- the targeted precondition no longer resolves
    edit(client, tp_id, [edit_case(tc_id=None, title="Replacement case")])

    r = client.post(
        f"/api/v1/test_design/plans/{tp_id}/clarification/{turn['clr_id']}/answer", json={"text": "irrelevant"}
    )
    assert r.status_code == 404 and r.json()["error"]["code"] == "item_not_found"

    turns = client.get(f"/api/v1/test_design/plans/{tp_id}/clarification").json()
    stored_turn = next(t for t in turns if t["clr_id"] == turn["clr_id"])
    assert stored_turn["answer"] is None and not stored_turn["skipped"]  # left unanswered
    assert client.get(f"/api/v1/test_design/plans/{tp_id}").json()["version"] == 2  # nothing new written


def test_skip_leaves_basis_untouched_and_is_excluded_from_the_next_pick(client, fake):
    tp_id = one_plan(client, fake)
    fake.contents = [plan_question("Does the account already exist?")]
    response_id = run_clarify(client, tp_id)[-1].data.response_id
    turn = persist_turn(client, tp_id, response_id)

    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarification/{turn['clr_id']}/skip")
    assert r.status_code == 200, r.text
    assert r.json()["skipped"] is True and r.json()["answer"] is None

    stored = client.get(f"/api/v1/test_design/plans/{tp_id}").json()
    assert stored["version"] == 1  # nothing written
    assert stored["content"]["cases"][0]["preconditions"][0]["basis"] == "assumption"

    # the next /clarify call picks the other open assumption (expected[0]), not the skipped one
    fake.contents = [plan_question("Is the error message really shown after a wrong password?")]
    run_clarify(client, tp_id)
    prompt = fake.messages[-1][1]["content"]
    assert '"path":"expected[0]"' in prompt


def test_reclarify_after_skip_of_the_only_open_item(client, fake):
    s = ready_session(client)
    only_one_assumption = case(
        preconditions=[{"description": "An account exists for test@example.com"}],
        expected=[{"finding_id": "f_001", "check": "attribute_equals", "attribute": "required", "value": ""}],
    )
    fake.contents = [answer(only_one_assumption)]
    tp_id = run_plan(client, s.id)[-1].data.result_id

    fake.contents = [plan_question("Does the account already exist?")]
    response_id = run_clarify(client, tp_id)[-1].data.response_id
    turn = persist_turn(client, tp_id, response_id)
    client.post(f"/api/v1/test_design/plans/{tp_id}/clarification/{turn['clr_id']}/skip")

    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarify")
    assert r.status_code == 409 and r.json()["error"]["code"] == "no_open_assumptions"


def test_list_turns_oldest_first(client, fake):
    tp_id = one_plan(client, fake)

    fake.contents = [plan_question("Q1")]
    r1 = run_clarify(client, tp_id)[-1].data.response_id
    t1 = persist_turn(client, tp_id, r1)
    client.post(f"/api/v1/test_design/plans/{tp_id}/clarification/{t1['clr_id']}/skip")

    fake.contents = [plan_question("Q2")]
    r2 = run_clarify(client, tp_id)[-1].data.response_id
    t2 = persist_turn(client, tp_id, r2)

    listed = client.get(f"/api/v1/test_design/plans/{tp_id}/clarification").json()
    assert [t["clr_id"] for t in listed] == [t1["clr_id"], t2["clr_id"]]


def test_clarification_turn_and_request_errors(client, fake):
    tp_id = one_plan(client, fake)
    fake.contents = [plan_question("Does the account already exist?")]
    response_id = run_clarify(client, tp_id)[-1].data.response_id
    turn = persist_turn(client, tp_id, response_id)

    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarification/clr_01JD0000000000000000000001/skip")
    assert r.status_code == 404 and r.json()["error"]["code"] == "clarification_not_found"

    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarification/{turn['clr_id']}/skip")
    assert r.status_code == 200, r.text
    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarification/{turn['clr_id']}/skip")
    assert r.status_code == 409 and r.json()["error"]["code"] == "clarification_closed"
    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarification/{turn['clr_id']}/answer", json={"text": "x"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "clarification_closed"

    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarification", json={"response_id": "resp_bogus"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "response_not_found"

    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarification/{turn['clr_id']}/answer", json={"text": "  "})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_answer"


# ---------------------------------------------------------------- approval (Story 5.4)


def approve(client, tp_id, version, content_sha256):
    return client.post(
        f"/api/v1/test_design/plans/{tp_id}/approve",
        json={"version": version, "content_sha256": content_sha256},
    )


def clean_plan(client, fake) -> tuple[str, dict]:
    """A plan with no open assumptions left, as /approve requires."""
    tp_id = one_plan(client, fake)
    good = edit_case(tc_id="tc_1", preconditions=[], expected=[echeck(finding_id="f_003", check="visible")])
    r = edit(client, tp_id, [good])
    assert r.status_code == 200, r.text
    return tp_id, r.json()


def test_approve_clean_plan_records_and_returns_g1(client, fake):
    tp_id, stored = clean_plan(client, fake)
    r = approve(client, tp_id, stored["version"], stored["content_sha256"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["gate"] == "G1"
    assert body["session_id"] == stored["session_id"]
    assert body["target"] == {"kind": "test_plan", "id": tp_id, "version": stored["version"]}
    assert body["content_sha256"] == stored["content_sha256"]
    lines = store.read_jsonl(f"sessions/{stored['session_id']}/approvals.jsonl")
    assert len(lines) == 1 and lines[0]["gate"] == "G1"


def test_approve_refuses_open_assumptions(client, fake):
    tp_id = one_plan(client, fake)  # v1 has two open assumptions (see case() default)
    stored = client.get(f"/api/v1/test_design/plans/{tp_id}").json()
    r = approve(client, tp_id, stored["version"], stored["content_sha256"])
    assert r.status_code == 409
    body = r.json()["error"]
    assert body["code"] == "assumptions_remain"
    assert body["details"]["open"] == [
        {"tc_id": "tc_1", "path": "preconditions[0]"},
        {"tc_id": "tc_1", "path": "expected[0]"},
    ]
    assert store.read_jsonl(f"sessions/{stored['session_id']}/approvals.jsonl") == []


def test_approve_refuses_stale_version(client, fake):
    tp_id, stored = clean_plan(client, fake)  # v2, clean
    # re-edit to create v3, still passing v2 as the version to approve
    edit(client, tp_id, [edit_case(tc_id="tc_1", title="v3")], if_match=str(stored["version"]))
    r = approve(client, tp_id, stored["version"], stored["content_sha256"])
    assert r.status_code == 409
    body = r.json()["error"]
    assert body["code"] == "version_conflict" and body["details"]["latest_version"] == stored["version"] + 1


def test_approve_refuses_hash_mismatch(client, fake):
    tp_id, stored = clean_plan(client, fake)
    r = approve(client, tp_id, stored["version"], "ab" * 32)
    assert r.status_code == 409 and r.json()["error"]["code"] == "content_mismatch"
    assert store.read_jsonl(f"sessions/{stored['session_id']}/approvals.jsonl") == []


def test_reapprove_same_version_is_idempotent_and_records_again(client, fake):
    tp_id, stored = clean_plan(client, fake)
    r1 = approve(client, tp_id, stored["version"], stored["content_sha256"])
    r2 = approve(client, tp_id, stored["version"], stored["content_sha256"])
    assert r1.status_code == 200 and r2.status_code == 200
    lines = store.read_jsonl(f"sessions/{stored['session_id']}/approvals.jsonl")
    assert len(lines) == 2 and all(line["gate"] == "G1" for line in lines)


def test_gate_passes_after_approval_but_not_for_a_later_edited_version(client, fake):
    tp_id, stored = clean_plan(client, fake)
    approve(client, tp_id, stored["version"], stored["content_sha256"])
    gates.require("codegen.generate", stored["session_id"], tp_id, stored["version"])  # does not raise

    # editing to vN+1 leaves the new version unapproved
    edit(client, tp_id, [edit_case(tc_id="tc_1", title="edited again")], if_match=str(stored["version"]))
    with pytest.raises(gates.GateError):
        gates.require("codegen.generate", stored["session_id"], tp_id, stored["version"] + 1)


# ---------------------------------------------------------------- contradictory checks (Story 5.6)
#
# The real-plan shape: a precondition on the username field checks the value a later step fills in.
# Rule A: text_contains on an input/textarea/select. Rule B: a precondition reads the value a
# fill/select step of the same case enters into the same Finding.

FILLS_EMAIL = [{"action": "fill", "finding_id": "f_003", "value": "user"}, {"action": "click", "finding_id": "f_001"}]


def test_rule_a_text_contains_on_a_field():
    findings = {f.finding_id: f for f in sample_inspection(INS, "ses_x").findings}
    assert "use value_equals or visible" in plan.check_problem(CheckKind.text_contains, findings["f_003"])
    assert plan.check_problem(CheckKind.text_contains, findings["f_002"]) is None  # a button keeps text_contains
    editable = findings["f_002"].model_copy(update={"tag": "div", "attributes": {"contenteditable": "true"}})
    assert plan.check_problem(CheckKind.text_contains, editable) is None
    textarea = findings["f_003"].model_copy(update={"tag": "textarea"})
    select = findings["f_003"].model_copy(update={"tag": "select"})
    assert plan.check_problem(CheckKind.text_contains, textarea) and plan.check_problem(CheckKind.text_contains, select)


@pytest.mark.parametrize(
    ("check", "attribute", "value", "finding_id", "problem"),
    [
        (CheckKind.value_equals, None, "user", "f_003", True),
        (CheckKind.text_contains, None, "user", "f_003", True),
        (CheckKind.attribute_equals, "value", "user", "f_003", True),
        (CheckKind.attribute_equals, "placeholder", "user", "f_003", False),
        (CheckKind.value_equals, None, "", "f_003", False),  # empty before it is filled: fine
        (CheckKind.value_equals, None, "other", "f_003", False),  # a different value
        (CheckKind.value_equals, None, "user", "f_001", False),  # a different Finding
        (CheckKind.visible, None, None, "f_003", False),
    ],
)
def test_rule_b_precondition_reads_the_filled_value(check, attribute, value, finding_id, problem):
    steps = [(StepAction.click, "f_002", None), (StepAction.fill, "f_003", "user")]
    found = plan.precondition_problem(finding_id, check, attribute, value, steps)
    assert (found is not None) is problem
    if problem:
        assert found.startswith("precondition checks the value steps[1] enters")


@pytest.mark.parametrize(
    ("pre", "message"),
    [
        ({"finding_id": "f_003", "check": "text_contains", "value": "user"}, "use value_equals or visible"),
        ({"finding_id": "f_003", "check": "value_equals", "value": "user"}, "precondition checks the value steps[0]"),
    ],
)
def test_draft_contradictory_precondition_is_retried_then_withheld(client, fake, pre, message):
    s = ready_session(client)
    bad = case(
        title="Contradictory", preconditions=[{"description": "username can be filled", **pre}], steps=FILLS_EMAIL
    )
    fake.contents = [answer(bad, case())] * 3
    events = run_plan(client, s.id)
    assert events[-1].event == "job_done"
    feedback = fake.messages[1][-1]["content"]
    assert "preconditions[0]: " in feedback and message in feedback
    stored = client.get(f"/api/v1/test_design/plans/{events[-1].data.result_id}").json()
    assert [c["title"] for c in stored["content"]["cases"]] == ["Login fails with a wrong password"]


def test_draft_allowed_checks_are_accepted(client, fake):
    s = ready_session(client)
    ok = case(
        title="Allowed",
        preconditions=[
            {"description": "username is empty", "finding_id": "f_003", "check": "value_equals", "value": ""}
        ],
        steps=FILLS_EMAIL,
        # an expected result may check the value the steps entered; text_contains on a button is fine
        expected=[
            {"finding_id": "f_003", "check": "value_equals", "value": "user"},
            {"finding_id": "f_002", "check": "text_contains", "value": "Sign"},
        ],
    )
    fake.contents = [answer(ok)]
    events = run_plan(client, s.id)
    assert events[-1].event == "job_done" and len(fake.messages) == 1


@pytest.mark.parametrize(
    ("items", "path", "message"),
    [
        ({"preconditions": [echeck("f_003", "u", "text_contains", value="user")]}, "preconditions[0]", "value_equals"),
        ({"preconditions": [echeck("f_003", "u", "value_equals", value="user")]}, "preconditions[0]", "steps[0]"),
        (
            {"preconditions": [echeck("f_003", "u", "attribute_equals", "value", "user")]},
            "preconditions[0]",
            "steps[0]",
        ),
        ({"expected": [echeck("f_003", "u", "text_contains", value="user")]}, "expected[0]", "value_equals"),
    ],
)
def test_edit_contradictory_check_is_rejected(client, fake, items, path, message):
    tp_id = one_plan(client, fake)
    bad = edit_case(tc_id="tc_1", steps=[estep("fill", "f_003", "user")], **items)
    r = edit(client, tp_id, [bad])
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_plan"
    problems = r.json()["error"]["details"]["problems"]
    assert problems[0]["tc_id"] == "tc_1" and problems[0]["path"] == path and message in problems[0]["message"]
    assert client.get(f"/api/v1/test_design/plans/{tp_id}").json()["version"] == 1


def test_edit_rule_b_ignores_expected_results(client, fake):
    tp_id = one_plan(client, fake)
    good = edit_case(
        tc_id="tc_1",
        steps=[estep("fill", "f_003", "user")],
        preconditions=[echeck("f_003", "username is shown", "visible")],
        expected=[echeck("f_003", "username kept", "value_equals", value="user")],
    )
    r = edit(client, tp_id, [good])
    assert r.status_code == 200, r.text


def test_legacy_plan_answer_is_refused_and_left_untouched(client, fake):
    tp_id = one_plan(client, fake)
    stored = client.get(f"/api/v1/test_design/plans/{tp_id}").json()
    content = stored["content"]
    # a version stored before 5.6: preconditions[1] checks the Email text that steps[0] fills in
    content["cases"][0]["preconditions"][1].update(check="text_contains", value="test@example.com", basis="assumption")
    store.append_version("test_plan", tp_id, content, session_id=stored["session_id"], created_by="tester")
    v2 = client.get(f"/api/v1/test_design/plans/{tp_id}").json()
    assert v2["version"] == 2

    fake.contents = [plan_question("Does the account already exist?")]
    turn = persist_turn(client, tp_id, run_clarify(client, tp_id)[-1].data.response_id)
    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarification/{turn['clr_id']}/answer", json={"text": "yes"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_plan"
    problems = r.json()["error"]["details"]["problems"]
    assert {(p["tc_id"], p["path"]) for p in problems} == {("tc_1", "preconditions[1]")}
    assert any("value_equals or visible" in p["message"] for p in problems)
    assert any("steps[0] enters" in p["message"] for p in problems)
    after = client.get(f"/api/v1/test_design/plans/{tp_id}").json()
    assert after["version"] == 2 and after["content_sha256"] == v2["content_sha256"]


# ---------------------------------------------------------------- not-renderable checks (Story 6.2)
#
# Built on codegen's fixture (tests/codegen_samples.py): every targeted Finding has a stored
# locator, so an answered plan can go all the way through G1 and POST /api/v1/codegen/code.
# full_plan()'s tc_2 has two untargeted checks: expected[1] "contact line" (visible) and
# expected[2] "error message" (hidden); a test clears their `value` to make them unrenderable.

USAGE = "usage/model_calls.jsonl"
CONTACT_QUESTION = (
    'tc_2 "Help page from a direct link" expects "contact line" to be visible on the page, '
    "but no text was given to look for. What exact text does the page show?"
)
ERROR_QUESTION = (
    'tc_2 "Help page from a direct link" expects "error message" to be hidden on the page, '
    "but no text was given to look for. What exact text should not be shown?"
)


def unrenderable_plan(*, clear=("expected[1]",), assumption=False) -> tuple[str, str]:
    """(tp_id, session_id) of a stored v1 whose tc_2 items in `clear` have no value."""
    ses, ins, tp_id = new_id("ses"), new_id("ins"), new_id("tp")
    store.write_once(context.inspection_path(ins), codegen_inspection(ins, ses))
    data = full_plan(ins).model_dump(mode="json")
    for path in clear:
        data["cases"][1]["expected"][int(path[-2])]["value"] = None
    if assumption:
        data["cases"][0]["preconditions"][0]["basis"] = "assumption"
    store.append_version("test_plan", tp_id, TestPlanContent.model_validate(data), session_id=ses, created_by="tester")
    return tp_id, ses


def clarify_turn(client, tp_id) -> dict:
    """Run /clarify on the not-renderable path and return the turn it stored."""
    done = run_clarify(client, tp_id)[-1]
    assert done.event == "job_done" and done.data.result_kind == "clarification_turn"
    return next(t for t in plan.load_turns(tp_id) if t.clr_id == done.data.result_id).model_dump(mode="json")


def test_clarify_asks_assumptions_first_as_in_5_3(client, fake):
    tp_id, _ = unrenderable_plan(assumption=True)
    fake.contents = [plan_question("Does alice@example.com exist?")]
    done = run_clarify(client, tp_id)[-1]
    assert done.data.result_kind == "clarification" and done.data.response_id == done.job_id
    prompt = fake.messages[-1][1]["content"]
    assert '"tc_id":"tc_1"' in prompt and '"path":"preconditions[0]"' in prompt
    turn = persist_turn(client, tp_id, done.data.response_id)
    assert turn["reason"] == "assumption" and turn["path"] == "preconditions[0]"


def test_clarify_unrenderable_check_with_a_code_built_question(client, fake):
    tp_id, ses = unrenderable_plan()
    usage_before = len(store.read_jsonl(USAGE))
    events = run_clarify(client, tp_id)
    done = events[-1]
    assert done.event == "job_done" and done.data.result_kind == "clarification_turn"
    assert done.data.response_id is None and done.data.result_id.startswith("clr_")

    turns = client.get(f"/api/v1/test_design/plans/{tp_id}/clarification").json()
    assert len(turns) == 1
    turn = turns[0]
    assert turn["clr_id"] == done.data.result_id
    assert (turn["tc_id"], turn["path"], turn["reason"]) == ("tc_2", "expected[1]", "not_renderable")
    assert turn["target"] is None and turn["question"] == CONTACT_QUESTION
    assert turn["answer"] is None and not turn["skipped"]

    assert fake.messages == []  # no model call
    assert len(store.read_jsonl(USAGE)) == usage_before  # no usage line
    assert not store.exists(agent_loop.response_path(ses, done.job_id))  # no AssistantResponse written


def test_answer_sets_the_value_then_g1_and_codegen_succeed(client, fake):
    tp_id, ses = unrenderable_plan()
    turn = clarify_turn(client, tp_id)

    r = client.post(
        f"/api/v1/test_design/plans/{tp_id}/clarification/{turn['clr_id']}/answer", json={"text": "  Invalid password "}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["version"] == 2 and body["created_by"] == "tester"
    item = body["content"]["cases"][1]["expected"][1]
    assert item["value"] == "Invalid password" and item["basis"] == "tester_confirmed"
    assert item["description"] == "contact line" and item["check"] == "visible" and item["target"] is None
    assert unrenderable(TestPlanContent.model_validate(body["content"])) == []

    stored_turn = next(t for t in plan.load_turns(tp_id) if t.clr_id == turn["clr_id"])
    assert stored_turn.answer == "Invalid password" and stored_turn.answered_at is not None

    # the new version needs G1 again before code can be generated
    r = client.post("/api/v1/codegen/code", json={"tp_id": tp_id, "version": 2})
    assert r.status_code == 403
    assert approve(client, tp_id, 2, body["content_sha256"]).status_code == 200
    r = client.post("/api/v1/codegen/code", json={"tp_id": tp_id, "version": 2})
    assert r.status_code == 201, r.text
    assert fake.messages == []


def test_answer_refused_by_the_edit_rules(client, fake):
    tp_id, ses = unrenderable_plan()
    turn = clarify_turn(client, tp_id)
    stored = client.get(f"/api/v1/test_design/plans/{tp_id}").json()
    content = stored["content"]
    # a version stored before 5.6: text_contains on the Email field (f_001), which edits reject
    content["cases"][0]["expected"][6].update(target=content["cases"][0]["expected"][7]["target"])
    store.append_version("test_plan", tp_id, content, session_id=ses, created_by="tester")

    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarification/{turn['clr_id']}/answer", json={"text": "x"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_plan"
    assert client.get(f"/api/v1/test_design/plans/{tp_id}").json()["version"] == 2
    assert plan.find_turn(tp_id, turn["clr_id"]).answer is None  # still open


def test_skip_moves_to_the_next_unrenderable_check_then_nothing_is_left(client, fake):
    tp_id, ses = unrenderable_plan(clear=("expected[1]", "expected[2]"))
    first = clarify_turn(client, tp_id)
    assert first["path"] == "expected[1]"
    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarification/{first['clr_id']}/skip")
    assert r.status_code == 200 and r.json()["skipped"] is True

    second = clarify_turn(client, tp_id)
    assert (second["path"], second["question"]) == ("expected[2]", ERROR_QUESTION)
    client.post(f"/api/v1/test_design/plans/{tp_id}/clarification/{second['clr_id']}/skip")

    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarify")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "no_open_assumptions"
    assert r.json()["error"]["message"] == "nothing left to clarify"
    assert client.get(f"/api/v1/test_design/plans/{tp_id}").json()["version"] == 1  # skips write nothing

    # a skip keeps generation blocked
    stored = client.get(f"/api/v1/test_design/plans/{tp_id}").json()
    gates.record(
        "G1", ses, target=VersionRef(kind="test_plan", id=tp_id, version=1), content_sha256=stored["content_sha256"]
    )
    r = client.post("/api/v1/codegen/code", json={"tp_id": tp_id, "version": 1})
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_renderable"
    assert fake.messages == []


def test_nothing_to_clarify_when_plan_is_renderable(client, fake):
    tp_id, _ = unrenderable_plan(clear=())
    r = client.post(f"/api/v1/test_design/plans/{tp_id}/clarify")
    assert r.status_code == 409 and r.json()["error"]["code"] == "no_open_assumptions"
    assert fake.messages == []


def test_turns_stored_before_6_2_load_as_assumption(client, fake):
    tp_id, _ = unrenderable_plan(clear=())
    old = {"clr_id": "clr_old", "tc_id": "tc_1", "path": "preconditions[0]", "question": "Q?", "skipped": True}
    store.update_json(plan.clarification_path(tp_id), lambda _: {"turns": [old]}, expected_rev=None)
    turns = client.get(f"/api/v1/test_design/plans/{tp_id}/clarification").json()
    assert [t["reason"] for t in turns] == ["assumption"]


def test_repeated_clarify_reuses_the_open_unrenderable_turn(client, fake):
    tp_id, _ = unrenderable_plan()
    first = clarify_turn(client, tp_id)
    second = clarify_turn(client, tp_id)  # double click / retry before answering
    assert second["clr_id"] == first["clr_id"]
    assert len(plan.load_turns(tp_id)) == 1


# ---------------------------------------------------------------- approved / unrenderable (Story 6.6)


def test_approved_is_read_back_and_belongs_to_one_version(client, fake):
    tp_id, stored = clean_plan(client, fake)
    assert (stored["approved"], stored["unrenderable"]) == (False, [])
    assert approve(client, tp_id, stored["version"], stored["content_sha256"]).status_code == 200
    url = f"/api/v1/test_design/plans/{tp_id}"
    assert client.get(url).json()["approved"] is True
    cases = stored["content"]["cases"]
    cases[0]["title"] = "Reworded"
    r = client.put(url, json={"cases": cases}, headers={"If-Match": str(stored["version"])})
    assert r.status_code == 200, r.text
    assert r.json()["approved"] is False
    assert client.get(url).json()["approved"] is False
    assert client.get(url, params={"version": stored["version"]}).json()["approved"] is True


def test_approval_of_another_hash_does_not_count(client, fake):
    tp_id, stored = clean_plan(client, fake)
    target = VersionRef(kind="test_plan", id=tp_id, version=stored["version"])
    gates.record(gates.Gate.G1, stored["session_id"], target=target, content_sha256="ab" * 32)
    assert client.get(f"/api/v1/test_design/plans/{tp_id}").json()["approved"] is False


def test_plan_version_lists_unrenderable_checks(client, fake):
    tp_id, _ = unrenderable_plan(clear=("expected[1]",))
    body = client.get(f"/api/v1/test_design/plans/{tp_id}").json()
    assert body["unrenderable"] == [{"tc_id": "tc_2", "path": "expected[1]"}]
    turn = clarify_turn(client, tp_id)
    url = f"/api/v1/test_design/plans/{tp_id}/clarification/{turn['clr_id']}/answer"
    r = client.post(url, json={"text": "Call us"})
    assert r.status_code == 200, r.text
    assert (r.json()["unrenderable"], r.json()["approved"]) == ([], False)


def test_a_clarification_turn_follows_its_check_through_an_edit(client, fake):
    """Story 7.5: the editor adds and removes checks, and a turn is addressed by position."""
    tp_id = one_plan(client, fake)
    first = echeck(finding_id="f_003", check="visible", description="The first expectation")
    second = echeck(finding_id="f_003", check="visible", description="The second expectation")
    third = echeck(finding_id="f_003", check="visible", description="The third expectation")
    tc_id = "tc_1"
    assert edit(client, tp_id, [edit_case(tc_id=tc_id, expected=[first, second, third])]).status_code == 200
    content = plan.TestPlanContent.model_validate(client.get(f"/api/v1/test_design/plans/{tp_id}").json()["content"])
    for index in (0, 1):
        item = plan.OpenAssumption(tc_id=tc_id, path=f"expected[{index}]", item=content.cases[0].expected[index])
        plan.add_turn(tp_id, f"question {index}", item)

    # the first check is removed and one is added: the second is now expected[0]
    added = echeck(finding_id="f_003", check="visible", description="An added expectation")
    response = edit(client, tp_id, [edit_case(tc_id=tc_id, expected=[second, third, added])], if_match="2")
    assert response.status_code == 200, response.text

    turns = plan.load_turns(tp_id)
    assert [(t.question, t.path) for t in turns] == [("question 1", "expected[0]")]


def test_a_turn_stays_with_a_check_that_is_reworded_or_given_a_new_value():
    def item(description, value="a"):
        return plan.ExpectedResult(
            target=fref("f_003"), description=description, check="value_equals", value=value, basis="assumption"
        )

    one, two = item("first"), item("second")
    assert plan._moved([one, two], [one, item("second, reworded")]) == {0: 0, 1: 1}
    assert plan._moved([one, two], [one, item("second", value="b")]) == {0: 0, 1: 1}
    assert plan._moved([one, two], [two]) == {1: 0}
