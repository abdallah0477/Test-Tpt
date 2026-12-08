"""Story 5.1: grounded test plan draft, stored as version 1 (fake model_client.call).

Sample page (tests/samples.py): f_001 password input (visible, required, id=pw),
f_002 "Sign in" button (hidden), f_003 email input (visible, placeholder).
"""

import json

import pytest
from contracts import (
    Basis,
    CheckKind,
    ExpectedResult,
    FindingRef,
    Precondition,
    StepAction,
    TestPlanContent,
    TestStep,
    parse_event,
)
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app
from app.utils import model_client, store
from app.v1.test_design import plan
from app.v1.test_design.schemas import DraftCheck, DraftPrecondition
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
