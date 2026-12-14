import ast
import json
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from contracts import (
    Approval,
    AssistantResponse,
    ClarificationTurn,
    ErrorEnvelope,
    Finding,
    FindingRef,
    Inspection,
    JobDoneEvent,
    JobFailedEvent,
    JobProgressEvent,
    JobQueuedEvent,
    LocatorCandidate,
    ModelCallRecord,
    PlanClarificationTurn,
    Scope,
    ScopeFilters,
    Session,
    VersionEnvelope,
    canonical_json,
    content_sha256,
    is_id,
    new_id,
    parse_event,
    render_locator,
    ulid,
)

T0 = datetime(2026, 11, 20, 10, 0, 0, tzinfo=UTC)


def locator(strategy, args, rank=1, match_count=1, reliability="High"):
    return LocatorCandidate(strategy=strategy, args=args, match_count=match_count, rank=rank, reliability=reliability)


def sample_finding() -> Finding:
    return Finding(
        finding_id="f_001",
        tag="input",
        type="password",
        role="textbox",
        accessible_name="Password",
        label="Password",
        visible_text=None,
        attributes={"id": "password", "name": "password", "type": "password", "required": "", "minlength": "8"},
        visibility="visible",
        bbox={"x": 10, "y": 20.5, "width": 200, "height": 32},
        container="form#login",
        fingerprint={
            "role": "textbox",
            "accessible_name": "Password",
            "tag": "input",
            "type": "password",
            "container": "form#login",
            "id": "password",
            "name": "password",
            "data_testid": None,
            "label": "Password",
        },
        locators=[
            locator("label", {"text": "Password"}),
            locator("css", {"selector": "#password"}, rank=2, reliability="Medium"),
        ],
    )


def sample_inspection() -> Inspection:
    return Inspection(
        inspection_id=new_id("ins"),
        session_id=new_id("ses"),
        requested_url="http://localhost:3000/login",
        final_url="http://localhost:3000/login?next=/",
        captured_at=T0,
        status="partial",
        reason="1 element inside a cross-origin iframe",
        screenshot="inspections/ins_x/screenshot.png",
        counts={"total": 2, "visible": 1, "hidden": 0, "inaccessible": 1},
        findings=[sample_finding()],
    )


def roundtrip(model):
    raw = model.model_dump_json()
    again = type(model).model_validate_json(raw)
    assert again == model
    assert json.loads(again.model_dump_json()) == json.loads(raw)
    return json.loads(raw)


# ---------------------------------------------------------------- ids


def test_ulid_shape_and_order():
    a, b = ulid(1_000), ulid(2_000)
    assert len(a) == 26 and a < b


def test_new_id_prefix():
    sid = new_id("ses")
    assert sid.startswith("ses_") and is_id(sid, "ses") and not is_id(sid, "ins")
    with pytest.raises(ValueError):
        new_id("nope")


def test_canonical_hash_ignores_key_order():
    assert canonical_json({"b": 1, "a": [1, "é"]}) == '{"a":[1,"é"],"b":1}'.encode()
    assert content_sha256({"a": 1, "b": 2}) == content_sha256({"b": 2, "a": 1})


# ---------------------------------------------------------------- round-trips


def test_inspection_roundtrip_and_utc_z():
    data = roundtrip(sample_inspection())
    assert data["captured_at"].endswith("Z")
    assert data["findings"][0]["locators"][0]["expr"] == 'page.get_by_label("Password")'


def test_session_roundtrip():
    ins = new_id("ins")
    session = Session(
        session_id=new_id("ses"),
        inspection_ids=[ins],
        goals=[{"text": "test login", "set_at": T0}, {"text": "test invalid email", "set_at": T0}],
        scope=Scope(inspection_id=ins, refs=[FindingRef(inspection_id=ins, finding_id="f_001")]),
        confidence=0.4,
        clarification=[ClarificationTurn(clr_id=new_id("clr"), question="Which fields?", asked_at=T0)],
    )
    roundtrip(session)
    assert session.current_goal == "test invalid email"


def test_plan_clarification_turn_reason_defaults_and_roundtrips():
    old = {
        "clr_id": "clr_x",
        "tc_id": "tc_1",
        "path": "expected[0]",
        "question": "Which?",
        "asked_at": "2026-11-20T10:00:00Z",
    }
    assert PlanClarificationTurn.model_validate(old).reason == "assumption"  # stored before Story 6.2
    turn = PlanClarificationTurn(
        clr_id=new_id("clr"),
        tc_id="tc_2",
        path="expected[1]",
        reason="not_renderable",
        question="What text?",
        asked_at=T0,
    )
    assert roundtrip(turn)["reason"] == "not_renderable"
    with pytest.raises(ValidationError):
        PlanClarificationTurn(clr_id="clr_x", tc_id="tc_1", path="expected[0]", reason="other", question="?")


def test_session_filters_typed_with_defaults():
    old = Session.model_validate({"session_id": "ses_x", "filters": {}})  # session.json written before ScopeFilters
    assert old.filters == ScopeFilters() and old.filters.include_hidden is True
    session = Session(session_id="ses_x", filters=ScopeFilters(container="form#login", element_types=["input"]))
    assert roundtrip(session)["filters"]["container"] == "form#login"
    with pytest.raises(ValidationError):
        ScopeFilters(colour="red")


def test_scope_refs_must_match_its_inspection():
    with pytest.raises(ValidationError):
        Scope(inspection_id="ins_a", refs=[FindingRef(inspection_id="ins_b", finding_id="f_001")])


def test_approval_roundtrip_both_targets():
    roundtrip(Approval(gate="G0", session_id="ses_x", target={"origin": "http://localhost:3000"}, approved_at=T0))
    approval = Approval(
        gate="G1",
        session_id="ses_x",
        target={"kind": "test_plan", "id": "tp_x", "version": 2},
        content_sha256="ab" * 32,
        approved_at=T0,
    )
    assert roundtrip(approval)["target"]["version"] == 2


def test_model_call_record_roundtrip():
    record = ModelCallRecord(
        call_id=new_id("call"),
        session_id="ses_x",
        inspection_id="ins_x",
        feature="assistant",
        response_id=new_id("resp"),
        attempt=1,
        role="assistant",
        provider="ollama",
        model="qwen3:4b-instruct-2507-q4_K_M",
        setup="RTX 3060 Laptop 6GB, Ollama 0.40.16",
        prompt_tokens=1200,
        completion_tokens=300,
        total_tokens=1500,
        tokens_source="runtime",
        load_ms=10,
        wait_ms=0,
        response_ms=4200,
        started_at=T0,
        validation_outcome="failed_retried",
        reused=False,
    )
    roundtrip(record)


def test_assistant_response_roundtrip():
    ref = FindingRef(inspection_id="ins_x", finding_id="f_002")
    response = AssistantResponse(
        response_id=new_id("resp"),
        session_id="ses_x",
        inspection_id="ins_x",
        feature="assistant",
        created_at=T0,
        sections={
            "observed": [{"text": "The Password field is required.", "refs": [ref]}],
            "next_step": [{"text": "Confirm which error message is expected."}],
        },
        validation={"outcome": "blocked", "retries": 2, "errors": ["unknown ref f_099"], "blocked_count": 1},
        withheld_notice="1 claim was withheld because it could not be verified.",
        call_ids=[new_id("call")],
    )
    roundtrip(response)


def test_version_envelope_and_error_roundtrip():
    roundtrip(
        VersionEnvelope(
            kind="test_plan",
            id="tp_x",
            version=1,
            session_id="ses_x",
            created_at=T0,
            created_by="tester",
            content_sha256=content_sha256({"cases": []}),
            content={"cases": []},
        )
    )
    roundtrip(ErrorEnvelope(error={"code": "rev_conflict", "message": "stale", "details": {"current_rev": 3}}))


def test_unknown_fields_and_naive_datetimes_rejected():
    with pytest.raises(ValidationError):
        FindingRef(inspection_id="ins_x", finding_id="f_001", extra=1)
    with pytest.raises(ValidationError):
        FindingRef(inspection_id="ins_x", finding_id="button-1")
    with pytest.raises(ValidationError):
        Approval(gate="G0", session_id="s", target={"origin": "x"}, approved_at=datetime(2026, 1, 1))


def test_sse_event_union_roundtrip():
    events = [
        JobQueuedEvent(job_id="ins_x", step="queue", data={"position": 0}, ts=T0),
        JobProgressEvent(job_id="ins_x", step="extract", data={"message": "Extracting", "done": 3, "total": 10}),
        JobDoneEvent(job_id="ins_x", step="done", data={"result_kind": "inspection", "result_id": "ins_x"}),
        JobFailedEvent(job_id="ins_x", step="load", data={"error": {"code": "timeout", "message": "slow page"}}),
    ]
    for event in events:
        parsed = parse_event(event.model_dump_json())
        assert type(parsed) is type(event) and parsed == event
        assert set(json.loads(event.model_dump_json())) == {"event", "job_id", "step", "status", "ts", "data"}
    with pytest.raises(ValidationError):
        parse_event('{"event": "nope", "job_id": "x", "step": "s", "status": "done", "ts": "2026-01-01T00:00:00Z"}')


# ---------------------------------------------------------------- render_locator


@pytest.mark.parametrize(
    ("strategy", "args", "expected"),
    [
        ("role", {"role": "button", "name": "Sign In"}, 'page.get_by_role("button", name="Sign In")'),
        ("role", {"role": "link"}, 'page.get_by_role("link")'),
        (
            "role",
            {"role": "checkbox", "name": "Remember me", "exact": True},
            'page.get_by_role("checkbox", name="Remember me", exact=True)',
        ),
        ("label", {"text": "Password"}, 'page.get_by_label("Password")'),
        ("test_id", {"test_id": "login-submit"}, 'page.get_by_test_id("login-submit")'),
        ("css", {"selector": 'button[type="submit"]'}, "page.locator('button[type=\"submit\"]')"),
        ("css", {"selector": "#email"}, 'page.locator("#email")'),
        ("text", {"text": "Forgot password?"}, 'page.get_by_text("Forgot password?")'),
        ("text", {"text": "Sign up", "exact": False}, 'page.get_by_text("Sign up", exact=False)'),
    ],
)
def test_render_locator(strategy, args, expected):
    assert render_locator({"strategy": strategy, "args": args}) == expected
    assert locator(strategy, args).expr == expected
    ast.parse(expected)


@pytest.mark.parametrize(
    "text",
    ['He said "hi"', "it's", "both ' and \"", "back\\slash", "new\nline", "tab\there", "ünïcødé", "\x00"],
)
def test_render_locator_escaping_is_valid_python(text):
    expr = render_locator({"strategy": "text", "args": {"text": text}})
    call = ast.parse(expr, mode="eval").body
    assert ast.literal_eval(call.args[0]) == text


def test_render_locator_rejects_bad_args():
    with pytest.raises(ValueError):
        render_locator({"strategy": "xpath", "args": {"selector": "//a"}})
    with pytest.raises(ValueError):
        render_locator({"strategy": "role", "args": {"name": "x"}})
    with pytest.raises(ValueError):
        render_locator({"strategy": "css", "args": {"selector": "a", "nth": "1"}})
    with pytest.raises(ValidationError):
        locator("label", {"text": ""})


def test_locator_identity_ignores_arg_order():
    a = locator("role", {"role": "button", "name": "Go"})
    b = locator("role", {"name": "Go", "role": "button"}, rank=3, match_count=2, reliability="Low")
    assert a.identity() == b.identity()


def test_test_code_content_roundtrip_and_rules():
    from contracts import CodeCase, CodeCheck, CodeStep, Member, PageObject, TestCodeContent

    ref = FindingRef(inspection_id="ins_x", finding_id="f_001")
    member = Member(name="password_input", finding=ref, strategy="label", args={"text": "Password"})
    case = CodeCase(
        tc_id="tc_1",
        test_name="test_tc_1_login",
        title="Login",
        notes=["The user exists"],
        preconditions=[CodeCheck(member="password_input", check="visible", description="password")],
        steps=[
            CodeStep(action="goto", value="http://x/login"),
            CodeStep(action="fill", member="password_input", value="pw"),
        ],
        expected=[CodeCheck(check="url_contains", value="/home")],
    )
    content = TestCodeContent(
        tp_id="tp_x",
        plan_version=2,
        inspection_id="ins_x",
        page_objects=[PageObject(class_name="LoginPage", module="login_page", url="http://x/login", members=[member])],
        cases=[case],
    )
    roundtrip(content)
    assert TestCodeContent.model_validate_json(content.model_dump_json()) == content

    with pytest.raises(ValidationError):  # unknown member
        TestCodeContent.model_validate(
            {
                **content.model_dump(mode="json"),
                "cases": [{**case.model_dump(mode="json"), "steps": [{"action": "click", "member": "nope"}]}],
            }
        )
    with pytest.raises(ValidationError):  # duplicate member names
        PageObject(class_name="LoginPage", module="login_page", url="u", members=[member, member])
    with pytest.raises(ValidationError):  # bad locator args
        Member(name="x", finding=ref, strategy="role", args={"text": "x"})
    with pytest.raises(ValidationError):  # unsafe identifier
        Member(name="import os", finding=ref, strategy="label", args={"text": "x"})
    with pytest.raises(ValidationError):  # goto has no member
        CodeStep(action="goto", member="password_input", value="u")
    with pytest.raises(ValidationError):  # untargeted enabled
        CodeCheck(check="enabled")


def test_validation_record_roundtrip_and_passed_rule():
    from contracts import ValidationProblem, ValidationRecord

    problem = ValidationProblem(
        file="pages/login_page.py", line=3, rule="locator", message="not unique", member="email_input"
    )
    record = ValidationRecord(
        code_id="code_x", version=1, content_sha256="a" * 64, kind="static", passed=False, problems=[problem]
    )
    data = roundtrip(record)
    assert data["kind"] == "static" and data["checked_at"].endswith("Z")
    assert data["problems"][0] == {
        "file": "pages/login_page.py",
        "line": 3,
        "rule": "locator",
        "message": "not unique",
        "member": "email_input",
    }
    assert ValidationProblem(rule="ruff_unavailable", message="no ruff").file is None
    roundtrip(ValidationRecord(code_id="code_x", version=1, content_sha256="a" * 64, kind="static", passed=True))
    with pytest.raises(ValidationError):  # passed with problems
        ValidationRecord(code_id="c", version=1, content_sha256="a", kind="static", passed=True, problems=[problem])
    with pytest.raises(ValidationError):  # failed without problems
        ValidationRecord(code_id="c", version=1, content_sha256="a", kind="static", passed=False)
    with pytest.raises(ValidationError):  # unknown kind
        ValidationRecord(code_id="c", version=1, content_sha256="a", kind="other", passed=True)


def test_live_validation_record_roundtrip_and_old_lines_load():
    from contracts import MemberCount, ValidationRecord

    live = ValidationRecord(
        code_id="code_x",
        version=1,
        content_sha256="a" * 64,
        kind="live",
        passed=True,
        counts=[MemberCount(member="email_input", match_count=1)],
        final_url="http://a.test/login",
        browser_ms=12,
    )
    assert roundtrip(live)["counts"] == [{"member": "email_input", "match_count": 1}]
    old = {
        "code_id": "code_x",
        "version": 1,
        "content_sha256": "a" * 64,
        "kind": "static",
        "passed": True,
        "problems": [],
        "checked_at": "2026-12-01T10:00:00Z",
    }
    record = ValidationRecord.model_validate(old)
    assert record.counts is None and record.final_url is None and record.browser_ms is None


def test_locator_check_shapes_roundtrip():
    from contracts import LocatorCheckResult, LocatorToCheck, MemberCount, VerifyLocatorsRequest, is_id, new_id

    job_id = new_id("vfy")
    assert is_id(job_id, "vfy")
    roundtrip(
        VerifyLocatorsRequest(
            job_id=job_id,
            session_id="ses_x",
            url="http://a.test/",
            allowed_origins=["http://a.test"],
            locators=[LocatorToCheck(member="ok_button", strategy="role", args={"role": "button", "exact": True})],
        )
    )
    roundtrip(
        LocatorCheckResult(
            job_id=job_id,
            session_id="ses_x",
            final_url="http://a.test/",
            counts=[MemberCount(member="ok_button", match_count=2)],
            browser_ms=5,
            status="ok",
        )
    )
    with pytest.raises(ValidationError):
        LocatorCheckResult(job_id=job_id, session_id="s", browser_ms=0, status="passed")


def test_member_swapped_is_omitted_from_json_when_false():
    from contracts import Member

    stored = {
        "name": "password_input",
        "finding": {"inspection_id": "ins_x", "finding_id": "f_001"},
        "strategy": "label",
        "args": {"text": "Password"},
    }
    member = Member.model_validate(stored)  # the 6.1 shape
    assert member.swapped is False
    assert member.model_dump(mode="json") == stored
    swapped = Member.model_validate({**stored, "swapped": True})
    assert swapped.model_dump(mode="json") == {**stored, "swapped": True}
    assert Member.model_validate_json(swapped.model_dump_json()) == swapped


def _repair_member(status="ambiguous", **extra):
    from contracts import RepairMember

    ref = {"inspection_id": "ins_new", "finding_id": "f_002"}
    data = {
        "name": "remember_me_checkbox",
        "page": "LoginPage",
        "status": status,
        "old_finding": {"inspection_id": "ins_old", "finding_id": "f_003"},
        "old_locator": {"strategy": "label", "args": {"text": "Remember me", "exact": True}},
        "candidates": [
            {
                "finding": ref,
                "score": 0.7,
                "locator": locator("label", {"text": "Remember me always", "exact": True}).model_dump(),
            },
            {"finding": {"inspection_id": "ins_new", "finding_id": "f_003"}, "score": 0.6},
        ],
        **extra,
    }
    return RepairMember.model_validate(data), ref


def test_repair_answer_rules():
    member, ref = _repair_member()
    assert member.answer is None and member.resolution() is None
    picked, _ = _repair_member(
        answer={"choice": ref, "locator": {"strategy": "label", "args": {"text": "Remember me always", "exact": True}}}
    )
    assert picked.resolution().finding == FindingRef.model_validate(ref)
    assert picked.status == "ambiguous" and picked.chosen is None
    for choice in ("none", "skip"):
        assert _repair_member(answer={"choice": choice})[0].resolution() is None
    css = {"strategy": "css", "args": {"selector": "#x"}}
    bad = [
        {"choice": ref},  # a candidate needs its locator
        {"choice": "none", "locator": css},
        {"choice": ref, "locator": css},  # not its locator
        {"choice": {"inspection_id": "ins_new", "finding_id": "f_003"}, "locator": css},  # no unique locator
        {"choice": {"inspection_id": "ins_new", "finding_id": "f_009"}, "locator": css},  # not a candidate
    ]
    for answer in bad:
        with pytest.raises(ValidationError):
            _repair_member(answer=answer)
    with pytest.raises(ValidationError):  # missing takes no answer
        _repair_member(status="missing", answer={"choice": "none"})
