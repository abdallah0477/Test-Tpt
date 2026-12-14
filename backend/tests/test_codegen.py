"""Story 6.1: POST/GET /api/v1/codegen/code -- the I/O matrix of the spec, through the API.

Plans, Inspections and G1 approvals are written straight through store/gates: no model is
involved, and model_client/agent_loop are patched to fail if anything calls them.
"""

import threading

import pytest
from contracts import Gate, TestPlanContent, VersionRef, new_id
from fastapi.testclient import TestClient

from app.main import app
from app.utils import agent_loop, context, gates, model_client, store
from tests.codegen_samples import codegen_findings, codegen_inspection, full_plan


def _no_model(*_args, **_kwargs):
    raise AssertionError("codegen must not call the model")


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(model_client, "call", _no_model)
    monkeypatch.setattr(agent_loop, "run", _no_model)
    with TestClient(app) as c:
        yield c


class Setup:
    def __init__(self, findings=None):
        self.ses = new_id("ses")
        self.ins = new_id("ins")
        self.tp = new_id("tp")
        store.write_once(context.inspection_path(self.ins), codegen_inspection(self.ins, self.ses, findings))

    def plan_version(self, plan: TestPlanContent | None = None, approve: bool = True) -> int:
        envelope = store.append_version(
            "test_plan", self.tp, plan or full_plan(self.ins), session_id=self.ses, created_by="tester"
        )
        if approve:
            gates.record(
                Gate.G1,
                self.ses,
                target=VersionRef(kind="test_plan", id=self.tp, version=envelope.version),
                content_sha256=envelope.content_sha256,
            )
        return envelope.version


def generate(client, tp_id, version):
    return client.post("/api/v1/codegen/code", json={"tp_id": tp_id, "version": version})


def nothing_stored() -> bool:
    return store.list_dir("artifacts/test_code") == []


def edited_plan(s: Setup, **changes) -> TestPlanContent:
    data = full_plan(s.ins).model_dump(mode="json")
    data["cases"][0]["title"] = changes.get("title", data["cases"][0]["title"])
    return TestPlanContent.model_validate(data)


# ---------------------------------------------------------------- I/O matrix


def test_first_generation_stores_v1_with_files(client):
    s = Setup()
    v = s.plan_version()
    r = generate(client, s.tp, v)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["code_id"].startswith("code_") and body["version"] == 1 and body["versions"] == [1]
    assert body["changed"] is True and body["created_by"] == "codegen" and body["session_id"] == s.ses
    assert body["derived_from"] == [
        {"kind": "test_plan", "id": s.tp, "version": v},
        {"kind": "inspection", "id": s.ins, "version": 1},
    ]
    assert body["content"]["tp_id"] == s.tp and body["content"]["plan_version"] == v
    assert [f["path"] for f in body["files"]] == ["pages/login_page.py", "tests/test_login_page.py"]
    assert body["warnings"] == []
    stored = store.read_version("test_code", body["code_id"])
    assert stored.content_sha256 == body["content_sha256"]


def test_no_g1_is_refused_and_nothing_stored(client):
    s = Setup()
    v = s.plan_version(approve=False)
    r = generate(client, s.tp, v)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "gate_not_satisfied"
    assert r.json()["error"]["details"] == {"action": "codegen.generate"}
    assert nothing_stored()


def test_gate_runs_before_the_plan_content_is_checked(client):
    s = Setup()
    data = full_plan(s.ins).model_dump(mode="json")
    data["cases"][1]["expected"][1]["value"] = None
    v = s.plan_version(TestPlanContent.model_validate(data), approve=False)
    assert generate(client, s.tp, v).status_code == 403


def test_g1_on_another_version_does_not_count(client):
    s = Setup()
    s.plan_version()
    v2 = s.plan_version(edited_plan(s, title="v2"), approve=False)
    assert generate(client, s.tp, v2).status_code == 403
    assert nothing_stored()


def test_unrenderable_checks_are_refused_with_every_item(client):
    s = Setup()
    data = full_plan(s.ins).model_dump(mode="json")
    data["cases"][1]["expected"][1]["value"] = None
    data["cases"][1]["expected"][2]["value"] = None
    data["cases"][0]["preconditions"].append({"description": "a banner", "check": "hidden", "basis": "observed"})
    v = s.plan_version(TestPlanContent.model_validate(data))
    r = generate(client, s.tp, v)
    assert r.status_code == 409
    error = r.json()["error"]
    assert error["code"] == "not_renderable"
    assert error["details"]["items"] == [
        {"tc_id": "tc_1", "path": "preconditions[2]"},
        {"tc_id": "tc_2", "path": "expected[1]"},
        {"tc_id": "tc_2", "path": "expected[2]"},
    ]
    assert nothing_stored()


def test_finding_without_candidates_is_refused(client):
    findings = codegen_findings()
    findings[0]["locators"] = []
    s = Setup(findings)
    v = s.plan_version()
    r = generate(client, s.tp, v)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "no_locator"
    assert r.json()["error"]["details"] == {"finding_ids": ["f_001"]}
    assert nothing_stored()


def test_same_again_returns_latest_unchanged(client):
    s = Setup()
    v = s.plan_version()
    first = generate(client, s.tp, v).json()
    r = generate(client, s.tp, v)
    assert r.status_code == 200
    body = r.json()
    assert body["changed"] is False
    assert (body["code_id"], body["version"], body["content_sha256"]) == (
        first["code_id"],
        1,
        first["content_sha256"],
    )
    assert store.list_versions("test_code", first["code_id"]) == [1]


def test_newer_plan_version_appends_to_the_same_code_id(client):
    s = Setup()
    v1 = s.plan_version()
    first = generate(client, s.tp, v1).json()
    v2 = s.plan_version(edited_plan(s, title="Sign in, edited"))
    r = generate(client, s.tp, v2)
    assert r.status_code == 201
    body = r.json()
    assert body["code_id"] == first["code_id"] and body["version"] == 2 and body["versions"] == [1, 2]
    assert body["derived_from"][0] == {"kind": "test_plan", "id": s.tp, "version": v2}
    assert body["content"]["cases"][0]["test_name"] == "test_tc_1_sign_in_edited"
    assert store.list_dir("artifacts/test_code") == [first["code_id"]]


def test_unknown_plan_version_and_code(client):
    s = Setup()
    v = s.plan_version()
    r = generate(client, "tp_nope", 1)
    assert r.status_code == 404 and r.json()["error"]["code"] == "test_plan_not_found"
    r = generate(client, new_id("tp"), 1)
    assert r.status_code == 404 and r.json()["error"]["code"] == "test_plan_not_found"
    r = generate(client, s.tp, v + 1)
    assert r.status_code == 404 and r.json()["error"]["code"] == "version_not_found"
    r = client.get(f"/api/v1/codegen/code/{new_id('code')}")
    assert r.status_code == 404 and r.json()["error"]["code"] == "test_code_not_found"
    code_id = generate(client, s.tp, v).json()["code_id"]
    r = client.get(f"/api/v1/codegen/code/{code_id}", params={"version": 9})
    assert r.status_code == 404 and r.json()["error"]["code"] == "version_not_found"
    r = client.get("/api/v1/codegen/code", params={"tp_id": new_id("tp")})
    assert r.status_code == 404 and r.json()["error"]["code"] == "test_plan_not_found"
    assert nothing_stored() is False


# ---------------------------------------------------------------- reads


def test_get_after_restart_is_identical_and_list_by_plan(monkeypatch):
    monkeypatch.setattr(model_client, "call", _no_model)
    s = Setup()
    v = s.plan_version()
    with TestClient(app) as c:
        assert c.get("/api/v1/codegen/code", params={"tp_id": s.tp}).json() == []
        posted = generate(c, s.tp, v).json()
    with TestClient(app) as c:  # a fresh app lifespan: everything comes from disk
        got = c.get(f"/api/v1/codegen/code/{posted['code_id']}").json()
        pinned = c.get(f"/api/v1/codegen/code/{posted['code_id']}", params={"version": 1}).json()
        listed = c.get("/api/v1/codegen/code", params={"tp_id": s.tp}).json()
    for field in ("content", "files", "content_sha256", "version", "derived_from", "warnings"):
        assert got[field] == posted[field] == pinned[field] == listed[0][field], field
    assert len(listed) == 1


def test_warnings_are_recomputed_on_read(client):
    findings = codegen_findings()
    findings[0]["locators"][0]["match_count"] = 3
    s = Setup(findings)
    v = s.plan_version()
    body = generate(client, s.tp, v).json()
    assert body["warnings"] == [
        {
            "code": "no_unique_locator",
            "member": "email_input",
            "finding_id": "f_001",
            "message": "no stored locator of f_001 matches exactly one element",
        }
    ]
    assert "warnings" not in store.read_version("test_code", body["code_id"]).content
    assert client.get(f"/api/v1/codegen/code/{body['code_id']}").json()["warnings"] == body["warnings"]


def test_concurrent_generation_creates_one_code_id(client):
    s = Setup()
    v = s.plan_version()
    results = []

    def worker():
        results.append(generate(client, s.tp, v))

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert sorted(r.status_code for r in results) == [200, 200, 200, 201]
    assert len(store.list_dir("artifacts/test_code")) == 1
    assert len({r.json()["code_id"] for r in results}) == 1


def test_no_model_call_is_recorded(client):
    s = Setup()
    generate(client, s.tp, s.plan_version())
    lines = store.read_jsonl("usage/model_calls.jsonl")
    assert not [line for line in lines if line.get("feature") == "codegen"]


def test_generate_after_approving_through_the_test_design_endpoint(client):
    s = Setup()
    v = s.plan_version(approve=False)
    stored = client.get(f"/api/v1/test_design/plans/{s.tp}").json()
    r = client.post(
        f"/api/v1/test_design/plans/{s.tp}/approve",
        json={"version": v, "content_sha256": stored["content_sha256"]},
    )
    assert r.status_code == 200, r.text
    r = generate(client, s.tp, v)
    assert r.status_code == 201 and len(r.json()["files"]) == 2
