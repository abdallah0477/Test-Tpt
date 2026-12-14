"""Story 6.5: swap a locator and approve the code (G2) -- the I/O matrix of the spec, through the API.

Static records come from generation and /validate; live records are written by running /verify
against the fake Runner of test_codegen_verify.py. No model is involved.
"""

import pytest
from contracts import Gate, TestPlanContent, canonical_json, content_sha256, new_id

from app.utils import gates, store
from app.v1.codegen import validate
from tests import test_codegen_verify as live
from tests.codegen_samples import full_plan
from tests.test_codegen import Setup, edited_plan, generate
from tests.test_codegen_verify import generated, lines, run

client, runner = live.client, live.runner  # fixtures

CSS = {"strategy": "css", "args": {"selector": "#pw"}}  # f_002, rank 2
LABEL = {"strategy": "label", "args": {"text": "Password"}}  # f_002, rank 1 (the default)
MEMBER = "password_input"


def swap(client, code_id: str, version, body=CSS, member: str = MEMBER):
    headers = {} if version is None else {"If-Match": str(version)}
    return client.put(f"/api/v1/codegen/code/{code_id}/members/{member}", json=body, headers=headers)


def approve(client, body: dict, **changes):
    payload = {"version": body["version"], "content_sha256": body["content_sha256"], **changes}
    return client.post(f"/api/v1/codegen/code/{body['code_id']}/approve", json=payload)


def get(client, code_id: str, version: int | None = None) -> dict:
    params = {} if version is None else {"version": version}
    return client.get(f"/api/v1/codegen/code/{code_id}", params=params).json()


def member(body: dict, name: str = MEMBER) -> dict:
    return next(m for m in body["content"]["page_objects"][0]["members"] if m["name"] == name)


def versions(code_id: str) -> list[int]:
    return store.list_versions("test_code", code_id)


def g2(s: Setup) -> list:
    return [a for a in gates.approvals(s.ses) if a.gate is Gate.G2]


def error(response, status: int, code: str) -> dict:
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code, response.text
    return response.json()["error"].get("details")


def plan_without_password(s: Setup) -> TestPlanContent:
    data = full_plan(s.ins).model_dump(mode="json")
    for case in data["cases"]:
        for part in ("preconditions", "steps", "expected"):
            case[part] = [x for x in case[part] if (x.get("target") or {}).get("finding_id") != "f_002"]
    return TestPlanContent.model_validate(data)


# ---------------------------------------------------------------- swap


def test_swap_writes_a_new_version_that_differs_in_one_locator(client):
    s, v1 = generated(client)
    records = lines(v1["code_id"])
    r = swap(client, v1["code_id"], 1)
    assert r.status_code == 200, r.text
    v2 = r.json()

    assert (v2["version"], v2["versions"], v2["changed"], v2["approved"]) == (2, [1, 2], True, False)
    assert v2["created_by"] == "tester" and v2["session_id"] == s.ses
    assert v2["derived_from"] == [
        {"kind": "test_code", "id": v1["code_id"], "version": 1},
        {"kind": "test_plan", "id": s.tp, "version": 1},
        {"kind": "inspection", "id": s.ins, "version": 1},
    ]
    assert member(v2) == {**member(v1), **CSS, "swapped": True}
    expected = v1["content"]
    expected["page_objects"][0]["members"] = [
        member(v2) if m["name"] == MEMBER else m for m in expected["page_objects"][0]["members"]
    ]
    assert v2["content"] == expected
    assert canonical_json(v2["content"]["cases"]) == canonical_json(v1["content"]["cases"])
    assert content_sha256(v2["content"]) == v2["content_sha256"]
    assert '.locator("#pw")' in next(f["text"] for f in v2["files"] if f["path"].startswith("pages/"))
    assert lines(v1["code_id"]) == records  # nothing was validated or verified
    assert client.get(f"/api/v1/codegen/code/{v1['code_id']}/validation").json() == {
        "version": 2,
        "static": None,
        "live": None,
    }


def test_swap_accepts_a_non_unique_candidate_which_static_validation_then_fails(client):
    _, v1 = generated(client)
    name = next(m["name"] for m in v1["content"]["page_objects"][0]["members"] if m["finding"]["finding_id"] == "f_006")
    r = swap(client, v1["code_id"], 1, {"strategy": "role", "args": {"role": "link", "name": "Help"}}, name)
    assert r.status_code == 200, r.text
    assert [w["member"] for w in r.json()["warnings"]] == [name]
    record = client.post(f"/api/v1/codegen/code/{v1['code_id']}/validate", json={"version": 2}).json()
    assert record["passed"] is False and [p["rule"] for p in record["problems"]] == ["locator"]


def test_swap_to_the_locator_in_use_writes_nothing(client):
    _, v1 = generated(client)
    r = swap(client, v1["code_id"], 1, LABEL)
    assert r.status_code == 200, r.text
    assert (r.json()["changed"], r.json()["version"]) == (False, 1)
    assert "swapped" not in member(r.json())
    assert versions(v1["code_id"]) == [1]


@pytest.mark.parametrize(
    "body",
    [
        {"strategy": "css", "args": {"selector": "#nope"}},
        {"strategy": "label", "args": {"text": "Email"}},  # another Finding's candidate
        {"strategy": "label", "args": {"text": "Password", "exact": True}},
    ],
)
def test_swap_outside_the_candidates_is_refused(client, body):
    _, v1 = generated(client)
    details = error(swap(client, v1["code_id"], 1, body), 422, "not_a_candidate")
    assert details == {"member": MEMBER, "finding_id": "f_002"}
    assert versions(v1["code_id"]) == [1]


def test_swap_unknown_member_or_code(client):
    _, v1 = generated(client)
    error(swap(client, v1["code_id"], 1, member="nope"), 404, "member_not_found")
    error(swap(client, new_id("code"), 1), 404, "test_code_not_found")
    assert versions(v1["code_id"]) == [1]


def test_swap_needs_a_well_formed_if_match(client):
    _, v1 = generated(client)
    error(swap(client, v1["code_id"], None), 428, "if_match_required")
    error(swap(client, v1["code_id"], "abc"), 400, "invalid_if_match")
    assert versions(v1["code_id"]) == [1]
    assert swap(client, v1["code_id"], 'W/"1"').status_code == 200


def test_swap_on_a_stale_version_is_refused(client):
    _, v1 = generated(client)
    assert swap(client, v1["code_id"], 1).status_code == 200
    details = error(swap(client, v1["code_id"], 1, LABEL), 409, "version_conflict")
    assert details == {"latest_version": 2}
    assert versions(v1["code_id"]) == [1, 2]


# ---------------------------------------------------------------- regeneration


def test_regeneration_keeps_a_swap_while_the_finding_is_targeted(client):
    s, v1 = generated(client)
    assert swap(client, v1["code_id"], 1).status_code == 200

    same = generate(client, s.tp, 1)  # the same plan version: unchanged, swap included
    assert same.status_code == 200, same.text
    assert (same.json()["changed"], same.json()["version"]) == (False, 2)

    newer = generate(client, s.tp, s.plan_version(edited_plan(s, title="Sign in, edited")))
    assert newer.status_code == 201, newer.text
    assert newer.json()["version"] == 3
    assert member(newer.json()) == {**member(v1), **CSS, "swapped": True}
    others = [m for m in newer.json()["content"]["page_objects"][0]["members"] if m["name"] != MEMBER]
    assert others and others == [m for m in v1["content"]["page_objects"][0]["members"] if m["name"] != MEMBER]


def test_regeneration_keeps_a_swap_under_a_new_member_name(client):
    s, v1 = generated(client)
    name = next(m["name"] for m in v1["content"]["page_objects"][0]["members"] if m["finding"]["finding_id"] == "f_006")
    role = {"strategy": "role", "args": {"role": "link", "name": "Help"}}
    assert swap(client, v1["code_id"], 1, role, name).status_code == 200
    # an earlier stored version with another name for the same FindingRef
    latest = store.read_version("test_code", v1["code_id"])
    content = latest.content
    for m in content["page_objects"][0]["members"]:
        if m["name"] == name:
            m["name"] = "old_link"
    for case in content["cases"]:
        for item in [*case["preconditions"], *case["steps"], *case["expected"]]:
            if item.get("member") == name:
                item["member"] = "old_link"
    store.append_version("test_code", v1["code_id"], content, session_id=s.ses, created_by="tester")

    body = generate(client, s.tp, s.plan_version(edited_plan(s, title="again"))).json()
    assert member(body, name)["strategy"] == "role" and member(body, name)["swapped"] is True


def test_regeneration_drops_a_swap_once_the_finding_is_not_targeted(client):
    s, v1 = generated(client)
    assert swap(client, v1["code_id"], 1).status_code == 200
    body = generate(client, s.tp, s.plan_version(plan_without_password(s))).json()
    assert body["version"] == 3
    assert not [m for m in body["content"]["page_objects"][0]["members"] if m["finding"]["finding_id"] == "f_002"]
    assert not [m for m in body["content"]["page_objects"][0]["members"] if m.get("swapped")]


# ---------------------------------------------------------------- approve


def test_approve_records_g2_for_the_exact_version(client):
    s, v1 = generated(client)
    assert get(client, v1["code_id"])["approved"] is False
    run(client, v1["code_id"])
    r = approve(client, v1)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["gate"], body["session_id"], body["content_sha256"]) == ("G2", s.ses, v1["content_sha256"])
    assert body["target"] == {"kind": "test_code", "id": v1["code_id"], "version": 1}
    assert get(client, v1["code_id"])["approved"] is True
    assert client.get("/api/v1/codegen/code", params={"tp_id": s.tp}).json()[0]["approved"] is True
    assert approve(client, v1).status_code == 200  # re-approving is allowed
    assert len(g2(s)) == 2

    with pytest.raises(gates.GateNotImplementedError):  # G2 alone runs nothing
        gates.require("execution.run", s.ses, v1["code_id"], 1)


def test_approve_without_passing_checks_names_what_is_missing(client, runner):
    s, v1 = generated(client)
    assert error(approve(client, v1), 409, "not_validated") == {"missing": ["live"]}

    runner.counts = {MEMBER: 2}
    run(client, v1["code_id"])
    assert error(approve(client, v1), 409, "not_validated") == {"missing": ["live"]}

    v2 = swap(client, v1["code_id"], 1).json()  # no record at all
    assert error(approve(client, v2), 409, "not_validated") == {"missing": ["static", "live"]}
    assert g2(s) == []


@pytest.mark.parametrize("kind", ["static", "live"])
def test_the_latest_record_of_each_kind_decides(client, kind):
    s, v1 = generated(client)
    run(client, v1["code_id"])
    passed = validate.latest_record(v1["code_id"], 1, kind).model_dump(mode="json")
    failed = {**passed, "passed": False, "problems": [{"rule": "syntax", "message": "broken"}]}
    store.append_jsonl(validate.validation_path(v1["code_id"]), failed)
    assert error(approve(client, v1), 409, "not_validated") == {"missing": [kind]}

    other_hash = {**passed, "content_sha256": "0" * 64}
    store.append_jsonl(validate.validation_path(v1["code_id"]), other_hash)
    assert error(approve(client, v1), 409, "not_validated") == {"missing": [kind]}
    assert g2(s) == []

    store.append_jsonl(validate.validation_path(v1["code_id"]), passed)
    assert approve(client, v1).status_code == 200


def test_approve_old_version_wrong_hash_or_unknown_code(client):
    s, v1 = generated(client)
    run(client, v1["code_id"])
    error(approve(client, v1, content_sha256="0" * 64), 409, "content_mismatch")
    assert swap(client, v1["code_id"], 1).status_code == 200
    assert error(approve(client, v1), 409, "version_conflict") == {"latest_version": 2}
    error(approve(client, {**v1, "code_id": new_id("code")}), 404, "test_code_not_found")
    assert g2(s) == []


def test_a_swap_after_approval_is_unapproved_and_the_old_version_stays_approved(client):
    _, v1 = generated(client)
    run(client, v1["code_id"])
    assert approve(client, v1).status_code == 200
    v2 = swap(client, v1["code_id"], 1).json()
    assert v2["approved"] is False
    assert get(client, v1["code_id"])["approved"] is False
    assert get(client, v1["code_id"], 1)["approved"] is True

    # swapping back gives v1's locator but a new, unapproved version
    v3 = swap(client, v1["code_id"], 2, LABEL).json()
    assert (v3["version"], v3["approved"]) == (3, False)
