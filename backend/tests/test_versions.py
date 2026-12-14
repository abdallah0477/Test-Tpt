"""Stories 9.1 and 9.2: list the versions of a test plan or test code, diff two of them as text, restore one."""

import pytest
from contracts import Gate, TestPlanContent, VersionRef
from fastapi.testclient import TestClient

from app.main import app
from app.utils import agent_loop, gates, model_client, store, validation
from app.utils.code_render import render_code
from app.v1.maintenance import apply as applying
from app.v1.maintenance.compare import compare
from app.v1.versions import diff
from tests.test_codegen import _no_model
from tests.test_maintenance import CODE, OLD_LOGIN, SES, SITE, TP, demo_code, demo_plan, demo_rescans
from tests.test_maintenance_apply import runner, verify  # noqa: F401  (runner is a fixture)

API = "/api/v1/versions"


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def error(response, status: int, code: str) -> None:
    assert (response.status_code, response.json()["error"]["code"]) == (status, code), response.text


def reworded(plan: TestPlanContent) -> TestPlanContent:
    dumped = plan.model_dump(mode="json")
    dumped["cases"][0]["title"] = "The forgot password link is shown"
    return TestPlanContent.model_validate(dumped)


def store_plans():
    v1 = store.append_version("test_plan", TP, demo_plan(), session_id=SES, created_by="test_design")
    v2 = store.append_version("test_plan", TP, reworded(demo_plan()), session_id=SES, created_by="tester")
    gates.record(Gate.G1, SES, target=VersionRef(kind="test_plan", id=TP, version=2), content_sha256=v2.content_sha256)
    # an approval of v1 with another hash, and one of another artifact, are not v1's
    gates.record(Gate.G1, SES, target=VersionRef(kind="test_plan", id=TP, version=1), content_sha256="0" * 64)
    gates.record(Gate.G0, SES, origin=SITE)
    return v1, v2


def repaired_code():
    """Demo code v1 (codegen) and v2 written by maintenance from the demo repair (Story 8.5)."""
    content, sources = demo_code()
    rescans = demo_rescans()
    repair = compare(CODE, 1, content, sources, rescans, margin=0.1, threshold=0.6)
    after = applying.apply(content, repair)
    v2 = store.append_version("test_code", CODE, after, session_id=SES, created_by="maintenance",
                              derived_from=[VersionRef(kind="test_code", id=CODE, version=1)])  # fmt: skip
    return content, after, v2


def rebuild(file: dict, side: str) -> str:
    keep = {"from": ("same", "removed"), "to": ("same", "added")}[side]
    lines = [line["text"] for line in file["lines"] if line["op"] in keep]
    return "\n".join(lines) + "\n" if lines else ""


def rebuilds(result: dict, old: dict[str, str], new: dict[str, str]) -> None:
    """Every line of both sides is in the diff exactly once, in order."""
    assert {f["path"]: rebuild(f, "from") for f in result["files"] if f["status"] != "added"} == old
    assert {f["path"]: rebuild(f, "to") for f in result["files"] if f["status"] != "removed"} == new
    for file in result["files"]:
        old_numbers = [line["old_line"] for line in file["lines"] if line["op"] != "added"]
        new_numbers = [line["new_line"] for line in file["lines"] if line["op"] != "removed"]
        assert old_numbers == list(range(1, len(old_numbers) + 1))
        assert new_numbers == list(range(1, len(new_numbers) + 1))


# ---------------------------------------------------------------- list


def test_list_shows_each_version_with_its_approvals(client):
    v1, v2 = store_plans()

    response = client.get(f"{API}/test_plan/{TP}")

    assert response.status_code == 200, response.text
    listed = response.json()
    assert (listed["kind"], listed["id"], listed["session_id"]) == ("test_plan", TP, SES)
    first, second = listed["versions"]
    assert (first["version"], first["created_by"], first["content_sha256"], first["approvals"]) == (
        1, "test_design", v1.content_sha256, [],
    )  # fmt: skip
    assert (second["version"], second["created_by"], second["restored_from"], second["derived_from"]) == (
        2, "tester", None, [],
    )  # fmt: skip
    assert [a["gate"] for a in second["approvals"]] == ["G1"]
    assert second["approvals"][0]["approved_at"]


def test_list_includes_code_written_by_maintenance(client):
    _, _, v2 = repaired_code()
    gates.record(Gate.G2, SES, target=VersionRef(kind="test_code", id=CODE, version=2),
                 content_sha256=v2.content_sha256)  # fmt: skip

    listed = client.get(f"{API}/test_code/{CODE}").json()

    assert [(v["version"], v["created_by"]) for v in listed["versions"]] == [(1, "codegen"), (2, "maintenance")]
    assert listed["versions"][1]["derived_from"] == [{"kind": "test_code", "id": CODE, "version": 1}]
    assert [[a["gate"] for a in v["approvals"]] for v in listed["versions"]] == [[], ["G2"]]


# ---------------------------------------------------------------- diff


def test_plan_edit_is_one_line_removed_and_added(client):
    v1, v2 = store_plans()

    result = client.get(f"{API}/test_plan/{TP}/diff", params={"from": 1, "to": 2}).json()

    assert (result["from_version"], result["to_version"], result["identical"]) == (1, 2, False)
    assert (result["added"], result["removed"]) == (1, 1)
    (file,) = result["files"]
    assert (file["path"], file["status"]) == ("plan.json", "modified")
    changed = [(line["op"], line["text"].strip()) for line in file["lines"] if line["op"] != "same"]
    assert changed == [
        ("removed", '"title": "Forgot password link"'),
        ("added", '"title": "The forgot password link is shown"'),
    ]
    rebuilds(result, {"plan.json": diff.plan_text(v1.content)}, {"plan.json": diff.plan_text(v2.content)})


def test_from_may_be_newer_than_to(client):
    store_plans()

    result = client.get(f"{API}/test_plan/{TP}/diff", params={"from": 2, "to": 1}).json()

    changed = [(line["op"], line["text"].strip()) for line in result["files"][0]["lines"] if line["op"] != "same"]
    assert changed == [
        ("removed", '"title": "The forgot password link is shown"'),
        ("added", '"title": "Forgot password link"'),
    ]


def test_code_repair_changes_only_page_locators_and_urls(client):
    before, after, _ = repaired_code()

    response = client.get(f"{API}/test_code/{CODE}/diff", params={"from": 1, "to": 2})

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["identical"] is False
    status = {f["path"]: f["status"] for f in result["files"]}
    assert status == {
        "pages/login_page.py": "modified",
        "pages/success_page.py": "modified",
        "tests/test_login_page.py": "same",
    }
    changed = [(f["path"], line["op"], line["text"].strip()) for f in result["files"] for line in f["lines"]
               if line["op"] != "same"]  # fmt: skip
    pages = []
    for module, page, old_name, new_name, role in (
        ("login_page", "login", "Sign in", "Log in", "button"),
        ("success_page", "success", "Log out", "Sign out", "link"),
    ):
        path = f"pages/{module}.py"
        pages += [
            (path, "removed", f'"Page object for {SITE}/original/{page}.html"'),
            (path, "added", f'"Page object for {SITE}/modified/{page}.html"'),
            (path, "removed", f'URL = "{SITE}/original/{page}.html"'),
            (path, "added", f'URL = "{SITE}/modified/{page}.html"'),
            (path, "removed", f'return self.page.get_by_role("{role}", name="{old_name}", exact=True)'),
            (path, "added", f'return self.page.get_by_role("{role}", name="{new_name}", exact=True)'),
        ]
    assert changed == pages
    assert (result["added"], result["removed"]) == (6, 6)
    rebuilds(result, render_code(before), render_code(after))


def test_a_file_in_one_version_only_is_all_added_or_removed():
    result = diff.diff_files({"a.py": "x\ny\n", "b.py": "same\n"}, {"b.py": "same\n", "c.py": "z\n"})

    assert [(f.path, f.status, f.added, f.removed) for f in result] == [
        ("a.py", "removed", 0, 2),
        ("b.py", "same", 0, 0),
        ("c.py", "added", 1, 0),
    ]
    assert [line.op for line in result[0].lines] == ["removed", "removed"]


def test_lines_split_on_newlines_only():
    result = diff.diff_file("p.json", "a b\n", "a b\nc")
    assert [(line.op, line.text) for line in result.lines] == [("same", "a b"), ("added", "c")]


@pytest.mark.parametrize("pair", [(1, 1), (1, 2)])
def test_same_version_or_same_content_is_identical(client, pair):
    store.append_version("test_plan", TP, demo_plan(), session_id=SES, created_by="test_design")
    store.append_version("test_plan", TP, demo_plan(), session_id=SES, created_by="tester")

    result = client.get(f"{API}/test_plan/{TP}/diff", params={"from": pair[0], "to": pair[1]}).json()

    assert (result["identical"], result["added"], result["removed"]) == (True, 0, 0)
    assert {line["op"] for line in result["files"][0]["lines"]} == {"same"}


def test_errors_and_nothing_is_written(client, data_dir):
    store_plans()
    before = sorted(p.relative_to(data_dir) for p in data_dir.rglob("*"))

    error(client.get(f"{API}/repair/{TP}"), 404, "kind_not_found")
    error(client.get(f"{API}/repair/{TP}/diff", params={"from": 1, "to": 2}), 404, "kind_not_found")
    error(client.get(f"{API}/test_plan/tp_01JD0000000000000000000099"), 404, "artifact_not_found")
    error(client.get(f"{API}/test_code/{TP}"), 404, "artifact_not_found")
    error(client.get(f"{API}/test_plan/not-an-id"), 404, "artifact_not_found")
    error(client.get(f"{API}/test_plan/{TP}/diff", params={"from": 1, "to": 3}), 404, "version_not_found")
    error(client.get(f"{API}/test_plan/{TP}/diff", params={"from": 0, "to": 1}), 404, "version_not_found")
    error(client.get(f"{API}/test_plan/{TP}/diff", params={"from": 1}), 422, "validation_error")
    error(client.get(f"{API}/test_plan/{TP}/diff", params={"to": 1}), 422, "validation_error")
    client.get(f"{API}/test_plan/{TP}")
    client.get(f"{API}/test_plan/{TP}/diff", params={"from": 1, "to": 2})

    assert sorted(p.relative_to(data_dir) for p in data_dir.rglob("*")) == before


# ---------------------------------------------------------------- restore (Story 9.2)


def restore(client, kind: str, id: str, version: int, if_match: str | None):
    headers = {} if if_match is None else {"If-Match": if_match}
    return client.post(f"{API}/{kind}/{id}/restore", json={"version": version}, headers=headers)


def snapshot(data_dir) -> dict:
    """Every stored file and its bytes."""
    return {p.relative_to(data_dir): p.read_bytes() for p in sorted(data_dir.rglob("*")) if p.is_file()}


def three_plans():
    """Plan v1 (from an Inspection), v2 approved, v3 approved: three different contents."""
    inspection = VersionRef(kind="inspection", id=OLD_LOGIN, version=1)
    v1 = store.append_version("test_plan", TP, demo_plan(), session_id=SES, created_by="test_design",
                              derived_from=[inspection])  # fmt: skip
    v2 = store.append_version("test_plan", TP, reworded(demo_plan()), session_id=SES, created_by="tester",
                              derived_from=[VersionRef(kind="test_plan", id=TP, version=1), inspection])  # fmt: skip
    third = reworded(demo_plan()).model_dump(mode="json")
    third["cases"][1]["title"] = "Sign in, then out"
    v3 = store.append_version("test_plan", TP, third, session_id=SES, created_by="tester",
                              derived_from=[VersionRef(kind="test_plan", id=TP, version=2), inspection])  # fmt: skip
    for v in (v2, v3):
        gates.record(Gate.G1, SES, target=VersionRef(kind="test_plan", id=TP, version=v.version),
                     content_sha256=v.content_sha256)  # fmt: skip
    return v1, v2, v3


def test_restore_plan_v1_is_a_new_unapproved_version(client, data_dir):
    v1, _, _ = three_plans()
    before = snapshot(data_dir)

    response = restore(client, "test_plan", TP, 1, "3")

    assert response.status_code == 201, response.text
    result = response.json()
    assert (result["version"], result["restored_from"], result["changed"]) == (4, 1, True)
    assert result["created_by"] == "tester"
    assert (result["approvals"], result["plan_version"], result["latest_plan_version"]) == ([], None, None)
    inspection = {"kind": "inspection", "id": OLD_LOGIN, "version": 1}
    assert result["derived_from"] == [{"kind": "test_plan", "id": TP, "version": 1}, inspection]
    v4 = store.read_version("test_plan", TP, 4)
    assert (v4.content, v4.content_sha256, v4.session_id) == (v1.content, v1.content_sha256, SES)
    assert not gates.approved_version(SES, Gate.G1, v4)
    with pytest.raises(gates.GateError):
        gates.require("codegen.generate", SES, TP, 4)
    # the response is the new version's list entry, plus what restore adds
    listed = client.get(f"{API}/test_plan/{TP}").json()["versions"][-1]
    assert {k: result[k] for k in listed} == listed
    # identical to the version it restored; every earlier file untouched; only v4.json is new
    assert client.get(f"{API}/test_plan/{TP}/diff", params={"from": 1, "to": 4}).json()["identical"] is True
    after = snapshot(data_dir)
    assert {p: after[p] for p in before} == before
    assert [str(p) for p in after.keys() - before.keys()] == [f"artifacts/test_plan/{TP}/v4.json"]

    # restoring v2 then drops v2's own plan ref (v1) and keeps the Inspection
    again = restore(client, "test_plan", TP, 2, "4").json()
    assert (again["version"], again["restored_from"]) == (5, 2)
    assert again["derived_from"] == [{"kind": "test_plan", "id": TP, "version": 2}, inspection]


@pytest.mark.parametrize("version", [3, 2])
def test_restoring_the_latest_content_writes_nothing(client, data_dir, version):
    store_plans()
    store.append_version("test_plan", TP, reworded(demo_plan()), session_id=SES, created_by="tester")  # v3 == v2
    before = snapshot(data_dir)

    response = restore(client, "test_plan", TP, version, "3")

    assert response.status_code == 200, response.text
    result = response.json()
    assert (result["version"], result["changed"], result["restored_from"]) == (3, False, None)
    assert snapshot(data_dir) == before


@pytest.fixture
def run_client(runner, monkeypatch):  # noqa: F811
    monkeypatch.setattr(model_client, "call", _no_model)
    monkeypatch.setattr(agent_loop, "run", _no_model)
    with TestClient(app) as c:
        yield c


def test_restore_code_after_a_repair_must_pass_every_gate_again(run_client, data_dir):
    client = run_client
    gates.record(Gate.G0, SES, origin=SITE)
    store.append_version("test_plan", TP, demo_plan(), session_id=SES, created_by="test_design")
    store.append_version("test_plan", TP, reworded(demo_plan()), session_id=SES, created_by="tester")
    before_content, _, v2 = repaired_code()
    gates.record(Gate.G2, SES, target=VersionRef(kind="test_code", id=CODE, version=2),
                 content_sha256=v2.content_sha256)  # fmt: skip
    plans = {p: b for p, b in snapshot(data_dir).items() if p.parts[:2] == ("artifacts", "test_plan")}
    before = snapshot(data_dir)

    response = restore(client, "test_code", CODE, 1, '"2"')

    assert response.status_code == 201, response.text
    result = response.json()
    assert (result["version"], result["restored_from"], result["changed"], result["approvals"]) == (3, 1, True, [])
    # made from plan version 1; the latest plan is version 2 (allowed; the UI notes it)
    assert (result["plan_version"], result["latest_plan_version"]) == (1, 2)
    assert result["derived_from"] == [{"kind": "test_code", "id": CODE, "version": 1}]
    v3 = store.read_version("test_code", CODE, 3)
    assert v3.content == before_content.model_dump(mode="json")
    assert client.get(f"{API}/test_code/{CODE}/diff", params={"from": 1, "to": 3}).json()["identical"] is True
    after = snapshot(data_dir)
    assert {p: after[p] for p in before} == before
    assert {p: b for p, b in after.items() if p.parts[:2] == ("artifacts", "test_plan")} == plans  # plan untouched

    # no validation, no approvals: it may not run until static, live, G2 and G3 are done again
    assert validation.latest_record(CODE, 3, "static") is None
    assert validation.latest_record(CODE, 3, "live") is None
    for gate in (Gate.G2, Gate.G3):
        assert not gates.approved_version(SES, gate, v3)
    with pytest.raises(gates.GateError, match="no passing static check"):
        gates.require("execution.run", SES, CODE, 3)

    static = client.post(f"/api/v1/codegen/code/{CODE}/validate", json={"version": 3})
    assert static.status_code == 200 and static.json()["passed"], static.text
    with pytest.raises(gates.GateError, match="no passing live check"):
        gates.require("execution.run", SES, CODE, 3)
    assert verify(client, 3)["live"]["passed"]
    with pytest.raises(gates.GateError, match="G2"):
        gates.require("execution.run", SES, CODE, 3)
    g2 = client.post(f"/api/v1/codegen/code/{CODE}/approve", json={"version": 3, "content_sha256": v3.content_sha256})
    assert g2.status_code in (200, 201), g2.text
    with pytest.raises(gates.GateError, match="G3"):
        gates.require("execution.run", SES, CODE, 3)
    g3 = client.post("/api/v1/execution/approve",
                     json={"code_id": CODE, "version": 3, "content_sha256": v3.content_sha256})  # fmt: skip
    assert g3.status_code == 200, g3.text
    gates.require("execution.run", SES, CODE, 3)


def test_restore_refusals_write_nothing(client, data_dir):
    three_plans()
    before = snapshot(data_dir)

    error(restore(client, "test_plan", TP, 1, None), 428, "if_match_required")
    error(restore(client, "test_plan", TP, 1, "latest"), 400, "invalid_if_match")
    stale = restore(client, "test_plan", TP, 1, "2")
    error(stale, 409, "version_conflict")
    assert stale.json()["error"]["details"] == {"latest_version": 3}
    error(restore(client, "repair", TP, 1, "3"), 404, "kind_not_found")
    error(restore(client, "test_plan", "tp_01JD0000000000000000000099", 1, "1"), 404, "artifact_not_found")
    error(restore(client, "test_code", TP, 1, "1"), 404, "artifact_not_found")
    error(restore(client, "test_plan", TP, 7, "3"), 404, "version_not_found")
    error(client.post(f"{API}/test_plan/{TP}/restore", json={"version": 0}, headers={"If-Match": "3"}),
          422, "validation_error")  # fmt: skip

    assert snapshot(data_dir) == before


def test_a_version_written_meanwhile_is_a_conflict(client, data_dir, monkeypatch):
    """Another tab appends v4 after the If-Match check: the store refuses and nothing more is written."""
    three_plans()
    store.append_version("test_plan", TP, demo_plan(), session_id=SES, created_by="tester")  # v4
    before = snapshot(data_dir)
    real = store.list_versions
    monkeypatch.setattr(store, "list_versions", lambda kind, id: [v for v in real(kind, id) if v != 4])

    response = restore(client, "test_plan", TP, 2, "3")

    error(response, 409, "version_conflict")
    assert response.json()["error"]["details"] == {"latest_version": 4}
    assert snapshot(data_dir) == before
