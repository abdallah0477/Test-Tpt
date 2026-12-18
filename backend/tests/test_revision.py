"""Story 7.3: feedback on a run's test and a proposed revision of that case (fake model_client.call).

The plan is drafted through the API (as in test_test_design); the code version and the stored run
are written directly, since test_design only reads them. Running itself is in test_execution.
"""

import json

import pytest
from contracts import RunCase, RunResult, new_id, utc_now

from app.utils import store
from app.v1.test_design import prompts
from tests.test_assistant import client, fake, ref  # noqa: F401 - fixtures
from tests.test_test_design import INS, _complete, answer, case, echeck, edit, edit_case, ready_session, run_plan

EMAIL_VISIBLE = {"description": "The Email field is shown", "finding_id": "f_003", "check": "visible"}
ACCOUNT = {"description": "An account exists for test@example.com"}
ERROR = {"description": "error message", "check": "text_contains", "value": "Invalid"}
REQUIRED = {"finding_id": "f_001", "check": "attribute_equals", "attribute": "required", "value": ""}
NEW_VISIBLE = {"description": "the email field stays", "finding_id": "f_003", "check": "visible"}
STEPS = [
    {"action": "fill", "finding_id": "f_003", "value": "test@example.com"},
    {"action": "fill", "finding_id": "f_001", "value": "wrong-password"},
    {"action": "click", "finding_id": "f_002"},
]


def draft(*, fault=None, preconditions=None, steps=None, expected=None) -> str:
    """The model's revision; by default an exact copy of the plan's case."""
    body = case(
        preconditions=[dict(x) for x in (preconditions if preconditions is not None else [ACCOUNT, EMAIL_VISIBLE])],
        steps=[dict(x) for x in (steps if steps is not None else STEPS)],
        expected=[dict(x) for x in (expected if expected is not None else [ERROR, REQUIRED])],
    )
    return json.dumps({"application_fault": fault is not None, "fault_reason": fault, "cases": [_complete(body)]})


CHANGED = [{**ERROR, "value": "Wrong password"}, REQUIRED, NEW_VISIBLE]


def make_run(session_id: str, tp_id: str, *, plan_version=1, tc_id="tc_1", message="did not hold") -> str:
    """A finished run of code generated from that plan version."""
    target = {"inspection_id": INS, "finding_id": "f_003"}
    content = {
        "tp_id": tp_id,
        "plan_version": plan_version,
        "inspection_id": INS,
        "page_objects": [
            {
                "class_name": "LoginPage",
                "module": "login_page",
                "url": "http://localhost:5000/login",
                "members": [{"name": "email", "finding": target, "strategy": "label", "args": {"text": "Email"}}],
            }
        ],
        "cases": [
            {
                "tc_id": tc_id,
                "test_name": "test_login",
                "title": "Login",
                "steps": [{"action": "click", "member": "email"}],
                "expected": [{"member": "email", "check": "visible"}],
            }
        ],
    }
    code = store.append_version("test_code", new_id("code"), content, session_id=session_id, created_by="assistant")
    run_id = new_id("run")
    result = RunResult(
        run_id=run_id,
        code_id=code.id,
        version=1,
        content_sha256=code.content_sha256,
        status="failed",
        cases=[
            RunCase(
                tc_id=tc_id,
                test_name="test_login",
                status="failed",
                duration_ms=10,
                failed_at="expected result 1: the text “Invalid” is visible on the page",
                message=message,
                stack="Traceback " + "x" * 5000 + " the end",
            )
        ],
        browser_ms=10,
        started_at=utc_now(),
    )
    store.write_once(f"runs/{run_id}/request.json", {"run_id": run_id, "code_id": code.id, "version": 1})
    store.write_once(f"runs/{run_id}/run.json", result)
    return run_id


@pytest.fixture
def setup(client, fake):  # noqa: F811
    """(session, tp_id, run_id) with one plan and one finished run of it."""
    s = ready_session(client)
    fake.contents = [answer(case())]
    tp_id = run_plan(client, s.id)[-1].data.result_id
    fake.messages.clear()
    return s, tp_id, make_run(s.id, tp_id)


def comment(client, run_id, text="the message says Wrong password", tc_id="tc_1"):  # noqa: F811
    return client.post(f"/api/v1/execution/runs/{run_id}/feedback", json={"tc_id": tc_id, "text": text})


def ask(client, tp_id, run_id, tc_id="tc_1"):  # noqa: F811
    return client.post(f"/api/v1/test_design/plans/{tp_id}/revise", json={"run_id": run_id, "tc_id": tc_id})


def revised(client, tp_id, run_id):  # noqa: F811
    """The job's last event."""
    response = ask(client, tp_id, run_id)
    assert response.status_code == 202, response.text
    text = client.get(f"/api/v1/test_design/events/{response.json()['job_id']}").text
    return json.loads([line[5:] for line in text.splitlines() if line.startswith("data:")][-1])


def proposals(client, tp_id) -> list:  # noqa: F811
    return client.get(f"/api/v1/test_design/plans/{tp_id}/proposals").json()


def accept(client, tp_id, response_id, if_match="1"):  # noqa: F811
    headers = {} if if_match is None else {"If-Match": if_match}
    return client.post(f"/api/v1/test_design/plans/{tp_id}/proposals/{response_id}/accept", headers=headers)


def plan_of(client, tp_id) -> dict:  # noqa: F811
    return client.get(f"/api/v1/test_design/plans/{tp_id}").json()


def code_of(response) -> str:
    return response.json()["error"]["code"]


def propose(client, fake, tp_id, run_id, content) -> dict:  # noqa: F811
    assert comment(client, run_id).status_code == 200
    fake.contents = [content]
    last = revised(client, tp_id, run_id)
    assert last["event"] == "job_done" and last["data"]["result_kind"] == "proposal", last
    (proposal,) = proposals(client, tp_id)
    assert proposal["response_id"] == last["data"]["result_id"]
    return proposal


# ---------------------------------------------------------------- feedback


def test_feedback_is_appended_and_read_back(client, setup):  # noqa: F811
    _, _, run_id = setup
    assert comment(client, run_id, "first").status_code == 200
    assert comment(client, run_id, " second ").status_code == 200
    listed = client.get(f"/api/v1/execution/runs/{run_id}/feedback").json()
    assert [(f["tc_id"], f["text"]) for f in listed] == [("tc_1", "first"), ("tc_1", "second")]
    assert code_of(comment(client, run_id, tc_id="tc_9")) == "case_not_found"
    assert code_of(comment(client, run_id, "   ")) == "invalid_feedback"
    assert code_of(comment(client, new_id("run"))) == "run_not_found"


# ---------------------------------------------------------------- proposals


def test_wrong_value_gives_a_proposal_with_the_change_marked(client, fake, setup):  # noqa: F811
    _, tp_id, run_id = setup
    steps = [STEPS[0], {**STEPS[1], "value": "bad-password"}, STEPS[2]]
    proposal = propose(client, fake, tp_id, run_id, draft(steps=steps, expected=CHANGED))

    assert proposal["changes"] == [
        {"section": "steps", "status": "changed", "index": 1, "previous_index": 1},
        {"section": "expected", "status": "changed", "index": 0, "previous_index": 0},
        {"section": "expected", "status": "added", "index": 2, "previous_index": None},
    ]
    # changed and new are assumptions, even the new one the page already shows; unchanged keep their basis
    assert [e["basis"] for e in proposal["case"]["expected"]] == ["assumption", "observed", "assumption"]
    assert proposal["case"]["preconditions"] == proposal["previous"]["preconditions"]
    assert (proposal["application_warning"], proposal["plan_moved"], proposal["base_version"]) == (None, False, 1)
    assert plan_of(client, tp_id)["version"] == 1  # nothing is applied

    prompt = fake.messages[0][1]["content"]
    for block in ("findings", "current_case", "test_result", "tester_feedback"):
        assert f'<data name="{block}">' in prompt
    assert "the message says Wrong password" in prompt and "...[truncated]..." in prompt and "the end" in prompt
    assert len(prompt) < 6000 + prompts.STACK_LIMIT
    record = store.read_jsonl("usage/model_calls.jsonl")[-1]
    assert (record["feature"], record["response_id"], record["validation_outcome"]) == (
        "test_design",
        proposal["response_id"],
        "passed",
    )


def test_an_application_fault_is_warned_and_the_result_is_not_touched(client, fake, setup):  # noqa: F811
    _, tp_id, run_id = setup
    before = store.read_bytes(f"runs/{run_id}/run.json")
    proposal = propose(client, fake, tp_id, run_id, draft(fault="The page accepts a wrong password."))
    assert proposal["changes"] == [] and proposal["case"] == proposal["previous"]
    assert proposal["application_warning"].startswith("This failure looks like a fault in the application: The page")
    assert store.read_bytes(f"runs/{run_id}/run.json") == before
    # accepting an unchanged case writes no version
    accepted = accept(client, tp_id, proposal["response_id"]).json()
    assert (accepted["changed"], accepted["version"], proposals(client, tp_id)) == (False, 1, [])


@pytest.mark.parametrize(
    "broken",
    [
        {"expected": [ERROR]},  # drops a check
        {"expected": [{**ERROR, "value": ""}, REQUIRED]},  # empties the text looked for
        {"expected": [{**ERROR, "check": "visible"}, REQUIRED]},  # another check kind
        {"expected": [{**ERROR, "finding_id": "f_001", "check": "visible"}, REQUIRED]},  # another target
        {"expected": [ERROR, {**REQUIRED, "attribute": "id"}]},  # another attribute
        {"preconditions": [EMAIL_VISIBLE]},  # drops a free-text precondition
        {"steps": [{"action": "click", "finding_id": "f_999"}]},  # breaks 5.1's rules
    ],
)
def test_a_draft_that_removes_weakens_or_breaks_rules_is_retried_then_withheld(client, fake, setup, broken):  # noqa: F811
    _, tp_id, run_id = setup
    comment(client, run_id)
    fake.contents = [draft(**broken)] * 3
    last = revised(client, tp_id, run_id)
    assert (last["event"], last["data"]["error"]["code"]) == ("job_failed", "no_proposal"), last
    assert len(fake.messages) == 3 and "validation_errors" in fake.messages[-1][-1]["content"]
    assert proposals(client, tp_id) == [] and plan_of(client, tp_id)["version"] == 1
    outcomes = [r["validation_outcome"] for r in store.read_jsonl("usage/model_calls.jsonl")[-3:]]
    assert outcomes == ["failed_retried", "failed_retried", "blocked"]


def test_a_retry_that_keeps_the_check_is_stored_and_replaces_the_open_one(client, fake, setup):  # noqa: F811
    _, tp_id, run_id = setup
    first = propose(client, fake, tp_id, run_id, draft(expected=CHANGED))
    comment(client, run_id, "use Bad password")
    fake.contents = [draft(expected=[REQUIRED]), draft(expected=[{**ERROR, "value": "Bad password"}, REQUIRED])]
    assert revised(client, tp_id, run_id)["event"] == "job_done"
    (second,) = proposals(client, tp_id)
    assert second["response_id"] != first["response_id"]
    assert second["case"]["expected"][0]["value"] == "Bad password"
    assert "use Bad password" in fake.messages[-1][1]["content"]
    assert code_of(accept(client, tp_id, first["response_id"])) == "proposal_not_found"


def test_a_revision_that_changes_nothing_is_retried_and_only_the_latest_comment_is_the_request(client, fake, setup):  # noqa: F811
    _, tp_id, run_id = setup
    comment(client, run_id, "an older comment")
    comment(client, run_id)
    fake.contents = [draft(), draft(expected=CHANGED)]
    assert revised(client, tp_id, run_id)["event"] == "job_done"
    assert "identical to current_case" in fake.messages[1][-1]["content"]
    # asked once: a second unchanged answer is kept and shown as "changes nothing"
    comment(client, run_id, "check that the email is filled")
    fake.contents = [draft(), draft()]
    assert revised(client, tp_id, run_id)["event"] == "job_done"
    (proposal,) = proposals(client, tp_id)
    assert proposal["changes"] == [] and len(fake.messages) == 4
    feedback = json.loads(
        fake.messages[0][1]["content"].split('<data name="tester_feedback">\n')[1].split("\n</data>")[0]
    )
    assert feedback == {"latest_request": "the message says Wrong password", "earlier_comments": ["an older comment"]}


def test_nothing_is_revised_without_feedback(client, fake, setup):  # noqa: F811
    s, tp_id, run_id = setup
    response = ask(client, tp_id, run_id)
    assert (response.status_code, code_of(response)) == (409, "no_feedback")
    other = make_run(s.id, tp_id)
    comment(client, other)  # feedback on another run doesn't count
    assert code_of(ask(client, tp_id, run_id)) == "no_feedback"
    assert fake.messages == []


def test_run_guards(client, fake, setup):  # noqa: F811
    s, tp_id, run_id = setup
    assert code_of(ask(client, tp_id, new_id("run"))) == "run_not_found"
    assert code_of(ask(client, tp_id, run_id, "tc_9")) == "case_not_found"
    assert code_of(ask(client, tp_id, make_run(s.id, new_id("tp")))) == "run_of_another_plan"
    unfinished = new_id("run")
    store.write_once(f"runs/{unfinished}/request.json", {"run_id": unfinished})
    assert code_of(ask(client, tp_id, unfinished)) == "run_not_finished"


def test_a_deleted_case_is_refused(client, fake, setup):  # noqa: F811
    _, tp_id, run_id = setup
    comment(client, run_id)
    assert edit(client, tp_id, [edit_case()]).status_code == 200  # tc_1 replaced by a new case
    response = ask(client, tp_id, run_id)
    assert (response.status_code, code_of(response)) == (409, "case_deleted")
    assert fake.messages == []


def test_a_plan_that_moved_on_revises_the_latest_case_and_says_so(client, fake, setup):  # noqa: F811
    _, tp_id, run_id = setup
    latest = edit_case(tc_id="tc_1", title="Newer title", expected=[echeck(finding_id="f_003", check="visible")])
    assert edit(client, tp_id, [latest]).status_code == 200
    steps = [{"action": "fill", "finding_id": "f_003", "value": "y"}]
    content = draft(preconditions=[], steps=steps, expected=[NEW_VISIBLE])
    proposal = propose(client, fake, tp_id, run_id, content)
    assert (proposal["plan_moved"], proposal["base_version"], proposal["run_plan_version"]) == (True, 2, 1)
    assert proposal["case"]["title"] == "Newer title"
    assert "plan_changed_since_this_run" in fake.messages[0][1]["content"]


# ---------------------------------------------------------------- accept and discard


def test_accept_saves_a_version_that_needs_g1_again(client, fake, setup):  # noqa: F811
    s, tp_id, run_id = setup
    proposal = propose(client, fake, tp_id, run_id, draft(expected=CHANGED))
    assert accept(client, tp_id, proposal["response_id"], None).status_code == 428
    response = accept(client, tp_id, proposal["response_id"], "7")
    assert (response.status_code, code_of(response)) == (409, "version_conflict")

    response = accept(client, tp_id, proposal["response_id"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["version"], body["changed"], body["approved"]) == (2, True, False)
    saved = body["content"]["cases"][0]
    assert saved == proposal["case"]
    assert saved["expected"][2] == {
        "target": ref("f_003"),
        "description": "the email field stays",
        "check": "visible",
        "attribute": None,
        "value": None,
        "basis": "assumption",
    }
    assert proposals(client, tp_id) == []

    approval = {"version": 2, "content_sha256": body["content_sha256"]}
    refused = client.post(f"/api/v1/test_design/plans/{tp_id}/approve", json=approval)
    assert code_of(refused) == "assumptions_remain"
    generate = client.post("/api/v1/codegen/code", json={"tp_id": tp_id, "version": 2})
    assert (generate.status_code, code_of(generate)) == (403, "gate_not_satisfied")


def test_accept_refuses_a_case_edited_after_the_proposal(client, fake, setup):  # noqa: F811
    _, tp_id, run_id = setup
    proposal = propose(client, fake, tp_id, run_id, draft(expected=CHANGED))
    assert edit(client, tp_id, [edit_case(tc_id="tc_1")]).status_code == 200
    assert code_of(accept(client, tp_id, proposal["response_id"], "1")) == "version_conflict"
    assert code_of(accept(client, tp_id, proposal["response_id"], "2")) == "proposal_outdated"
    assert plan_of(client, tp_id)["version"] == 2


def test_discard_leaves_the_plan_alone(client, fake, setup):  # noqa: F811
    _, tp_id, run_id = setup
    proposal = propose(client, fake, tp_id, run_id, draft(expected=CHANGED))
    url = f"/api/v1/test_design/plans/{tp_id}/proposals/{proposal['response_id']}/discard"
    assert client.post(url).status_code == 200
    assert proposals(client, tp_id) == [] and plan_of(client, tp_id)["versions"] == [1]
    assert code_of(client.post(url)) == "proposal_not_found"
