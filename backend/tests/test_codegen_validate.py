"""Story 6.3: static validation of generated code -- the I/O matrix, through the API, and each check.

Nothing generated is ever imported or run: the checks parse text and run ruff on a temp folder.
"""

import subprocess
import sys

import pytest
from contracts import TestCodeContent, TestPlanContent, new_id
from fastapi.testclient import TestClient

from app.main import app
from app.utils import agent_loop, model_client, store
from app.utils.code_render import render_code
from app.v1.codegen import build, validate
from tests.codegen_samples import codegen_findings, codegen_inspection, finding, full_plan, loc, t
from tests.test_codegen import Setup, _no_model, generate

INS = "ins_01JD0000000000000000000000"
SES = "ses_01JD0000000000000000000000"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(model_client, "call", _no_model)
    monkeypatch.setattr(agent_loop, "run", _no_model)
    with TestClient(app) as c:
        yield c


def records(code_id: str) -> list[dict]:
    return store.read_jsonl(validate.validation_path(code_id))


def generated(client, findings=None) -> tuple[Setup, dict]:
    s = Setup(findings)
    r = generate(client, s.tp, s.plan_version())
    assert r.status_code == 201, r.text
    return s, r.json()


def tampered_version(s: Setup, body: dict, member: str, **changes) -> int:
    """Append a hand-edited copy of the generated content: one member's locator changed."""
    data = body["content"]
    for m in data["page_objects"][0]["members"]:
        if m["name"] == member:
            m.update(changes)
    content = TestCodeContent.model_validate(data)
    return store.append_version("test_code", body["code_id"], content, session_id=s.ses, created_by="codegen").version


def revalidate(client, code_id: str, version: int):
    return client.post(f"/api/v1/codegen/code/{code_id}/validate", json={"version": version})


# ---------------------------------------------------------------- I/O matrix


def test_clean_generation_appends_one_passed_record(client):
    _, body = generated(client)
    lines = records(body["code_id"])
    assert len(lines) == 1
    rec = lines[0]
    assert rec["passed"] is True and rec["problems"] == [], rec["problems"]
    assert (rec["code_id"], rec["version"], rec["kind"]) == (body["code_id"], 1, "static")
    assert rec["content_sha256"] == body["content_sha256"] and rec["checked_at"].endswith("Z")
    got = client.get(f"/api/v1/codegen/code/{body['code_id']}/validation", params={"version": 1})
    assert got.status_code == 200
    assert got.json() == {"version": 1, "static": rec, "live": None}
    assert client.get(f"/api/v1/codegen/code/{body['code_id']}/validation").json()["static"] == rec


def test_unchanged_generation_appends_no_record(client):
    s, body = generated(client)
    r = generate(client, s.tp, 1)
    assert r.status_code == 200 and r.json()["changed"] is False
    assert len(records(body["code_id"])) == 1


def test_revalidate_appends_a_second_record_and_404s(client):
    _, body = generated(client)
    r = revalidate(client, body["code_id"], 1)
    assert r.status_code == 200, r.text
    assert r.json()["passed"] is True and r.json()["version"] == 1
    lines = records(body["code_id"])
    assert len(lines) == 2 and lines[1] == r.json()
    latest = client.get(f"/api/v1/codegen/code/{body['code_id']}/validation", params={"version": 1}).json()
    assert latest["static"] == lines[1]

    r = revalidate(client, new_id("code"), 1)
    assert r.status_code == 404 and r.json()["error"]["code"] == "test_code_not_found"
    r = revalidate(client, "nope", 1)
    assert r.status_code == 404 and r.json()["error"]["code"] == "test_code_not_found"
    r = revalidate(client, body["code_id"], 9)
    assert r.status_code == 404 and r.json()["error"]["code"] == "version_not_found"
    r = client.get(f"/api/v1/codegen/code/{body['code_id']}/validation", params={"version": 9})
    assert r.status_code == 404 and r.json()["error"]["code"] == "version_not_found"
    assert len(records(body["code_id"])) == 2


def test_version_without_record_reads_null(client):
    s, body = generated(client)
    v2 = tampered_version(s, body, "help_link")  # unchanged member, appended without validation
    got = client.get(f"/api/v1/codegen/code/{body['code_id']}/validation", params={"version": v2}).json()
    assert got == {"version": v2, "static": None, "live": None}


def test_non_unique_locator_fails_with_member(client):
    s, body = generated(client)
    # f_006's rank-1 candidate is stored with match_count 2
    v2 = tampered_version(s, body, "help_link", strategy="role", args={"role": "link", "name": "Help"})
    r = revalidate(client, body["code_id"], v2)
    rec = r.json()
    assert r.status_code == 200 and rec["passed"] is False and rec["version"] == v2
    assert [(p["rule"], p["member"], p["file"]) for p in rec["problems"]] == [
        ("locator", "help_link", "pages/login_page.py")
    ]
    files = {f["path"]: f["text"] for f in client.get(f"/api/v1/codegen/code/{body['code_id']}").json()["files"]}
    line = files["pages/login_page.py"].splitlines()[rec["problems"][0]["line"] - 1]
    assert line.strip() == "def help_link(self):"
    assert "2 elements" in rec["problems"][0]["message"]


def test_unobserved_locator_fails(client):
    s, body = generated(client)
    v2 = tampered_version(s, body, "email_input", strategy="label", args={"text": "E-mail address"})
    rec = revalidate(client, body["code_id"], v2).json()
    assert rec["passed"] is False
    assert [(p["rule"], p["member"]) for p in rec["problems"]] == [("locator", "email_input")]
    assert "not observed" in rec["problems"][0]["message"]


def test_missing_finding_fails():
    content = build.build("tp_X", 1, full_plan(INS), codegen_inspection(INS, SES))
    findings = [f for f in codegen_findings() if f["finding_id"] != "f_007"]
    problems = validate.check_locators(content, codegen_inspection(INS, SES, findings))
    assert [(p.rule, p.member) for p in problems] == [("locator", "element_7")]
    assert "f_007" in problems[0].message


def test_ruff_missing_is_a_failure(client, monkeypatch):
    def missing():
        raise FileNotFoundError("ruff binary not found")

    monkeypatch.setattr(validate, "ruff_bin", missing)
    _, body = generated(client)
    rec = records(body["code_id"])[0]
    assert rec["passed"] is False
    assert [p["rule"] for p in rec["problems"]] == ["ruff_unavailable"]


def test_ruff_timeout_and_abnormal_exit_are_failures(tmp_path, monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], validate.RUFF_TIMEOUT_S)

    monkeypatch.setattr(validate.subprocess, "run", timeout)
    assert [p.rule for p in validate.check_ruff(tmp_path)] == ["ruff_unavailable"]

    def crash(*args, **kwargs):
        return subprocess.CompletedProcess(args[0], 2, stdout="", stderr="error: boom")

    monkeypatch.setattr(validate.subprocess, "run", crash)
    problems = validate.check_ruff(tmp_path)
    assert [p.rule for p in problems] == ["ruff_unavailable"] and "boom" in problems[0].message


def test_hostile_page_text_renders_and_passes(client):
    name = '"); import os #'
    findings = codegen_findings()
    findings[2] = finding(
        "f_003", "button", [loc("role", {"role": "button", "name": name})], role="button", accessible_name=name
    )
    _, body = generated(client, findings)
    assert any(m["name"] == "import_os_button" for m in body["content"]["page_objects"][0]["members"])
    rec = records(body["code_id"])[0]
    assert rec["passed"] is True, rec["problems"]


# ---------------------------------------------------------------- the checks one by one


def golden_files() -> dict[str, str]:
    return render_code(build.build("tp_X", 3, full_plan(INS), codegen_inspection(INS, SES)))


def test_allowlist_accepts_the_golden_render():
    for path, text in golden_files().items():
        assert validate.check_allowlist(path, text, "login_page") == [], path


@pytest.mark.parametrize(
    "source",
    [
        "import os",
        "import subprocess",
        "import socket",
        "import sys",
        "import json",
        "import playwright",
        "from playwright import sync_api",
        "from pages.other_page import OtherPage",
        "from . import login_page",
        "from re import *",
        "import re as __re__",
        "x = os",
        "subprocess.run(['ls'])",
        "socket",
        "sys.exit()",
        "open('f')",
        "eval('1')",
        "exec('1')",
        "compile('1', 'f', 'exec')",
        "__import__('os')",
        "getattr(object, 'x')",
        "globals()",
        "locals()",
        "__builtins__",
        "x = ().__class__",
        "print(__file__)",
    ],
)
def test_allowlist_rejects(source):
    problems = validate.check_allowlist("tests/test_x.py", source + "\n", "login_page")
    assert problems and {p.rule for p in problems} == {"allowlist"}
    assert problems[0].file == "tests/test_x.py" and problems[0].line == 1


def test_allowlist_allows_init_and_open_methods_and_pytest():
    source = (
        "import pytest\nimport re\nfrom playwright.sync_api import Page, expect\n"
        "from pages.login_page import LoginPage\n\n\nclass A:\n    def __init__(self, page):\n"
        "        self.page = page\n\n    def open(self):\n        self.page.goto('x')\n"
    )
    assert validate.check_allowlist("pages/a.py", source, "login_page") == []


def test_syntax_error_is_reported_with_line():
    problems = validate.check_syntax("tests/test_x.py", "x = 1\ndef broken(:\n")
    assert [(p.file, p.line, p.rule) for p in problems] == [("tests/test_x.py", 2, "syntax")]
    assert validate.check_allowlist("tests/test_x.py", "def broken(:\n", "login_page") == []


def test_ruff_finding_maps_to_file_line_rule(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text('"""Doc."""\n\nimport re\n', encoding="utf-8")
    problems = validate.check_ruff(tmp_path)
    assert [(p.file, p.line, p.rule) for p in problems] == [("tests/test_x.py", 3, "F401")]


def test_ruff_on_the_golden_render_is_clean(tmp_path):
    for path, text in golden_files().items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    assert validate.check_ruff(tmp_path) == []


def test_validation_never_imports_the_generated_files(client):
    _, body = generated(client)
    revalidate(client, body["code_id"], 1)
    assert records(body["code_id"])[-1]["passed"] is True
    assert not [m for m in sys.modules if m == "pages" or m.startswith("pages.")]
    assert not [m for m in sys.modules if m.startswith("tests.test_login_page")]


def test_ruff_is_available_from_the_runtime_package():
    from ruff import find_ruff_bin

    assert validate.ruff_bin() == str(find_ruff_bin())


def test_a_render_that_imports_re_validates_clean():
    plan = TestPlanContent.model_validate(
        {
            "inspection_id": INS,
            "cases": [
                {
                    "tc_id": "tc_1",
                    "title": "Sign in",
                    "steps": [{"action": "click", "target": t(INS, "f_003")}],
                    "expected": [{"check": "url_contains", "value": "/home", "basis": "tester_confirmed"}],
                }
            ],
        }
    )
    content = build.build("tp_X", 1, plan, codegen_inspection(INS, SES))
    assert "import re\n" in render_code(content)["tests/test_login_page.py"]
    assert validate.run_checks(content, codegen_inspection(INS, SES)) == []
