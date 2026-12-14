"""Story 6.1: renderability rule, identifiers, builder and the deterministic renderer (no API)."""

import ast
import json

import pytest
from contracts import TestCodeContent, TestPlanContent

from app.utils.code_render import identifier, render_code, slug, unrenderable
from app.utils.errors import ApiError
from app.v1.codegen import build
from tests.codegen_samples import codegen_findings, codegen_inspection, finding, full_plan, loc, t

INS = "ins_01JD0000000000000000000000"
SES = "ses_01JD0000000000000000000000"
ALLOWED_IMPORTS = {"re", "playwright.sync_api"}


def built(plan=None, findings=None) -> TestCodeContent:
    return build.build("tp_X", 3, plan or full_plan(INS), codegen_inspection(INS, SES, findings))


GOLDEN_PAGE = """"Generated from test plan tp_X version 3. Do not edit; regenerate instead."

from playwright.sync_api import Page


class LoginPage:
    "Page object for http://localhost:5000/login"

    URL = "http://localhost:5000/login"

    def __init__(self, page: Page) -> None:
        self.page = page

    def open(self) -> None:
        self.page.goto(self.URL)

    @property
    def sign_in_button(self):
        return self.page.get_by_role("button", name="Sign in")

    @property
    def email_input(self):
        return self.page.get_by_label("Email")

    @property
    def password_input(self):
        return self.page.get_by_label("Password")

    @property
    def country_select(self):
        return self.page.get_by_label("Country")

    @property
    def remember_me_checkbox(self):
        return self.page.get_by_label("Remember me")

    @property
    def help_link(self):
        return self.page.get_by_text("Help")

    @property
    def element_7(self):
        return self.page.get_by_test_id("banner")
"""

GOLDEN_TESTS = r""""Generated from test plan tp_X version 3. Do not edit; regenerate instead."

import re

from playwright.sync_api import Page, expect

from pages.login_page import LoginPage


def test_tc_1_sign_in_with_remember_me(page: Page) -> None:
    "Sign in with remember me\n\nStays signed in.\n\nPrecondition (not automated): The user alice@example.com exists"
    p = LoginPage(page)
    p.open()
    expect(p.sign_in_button, "precondition: Sign in button").to_be_enabled()
    p.email_input.fill("alice@example.com")
    p.password_input.fill("s3cret")
    p.country_select.select_option("Egypt")
    p.remember_me_checkbox.check()
    p.remember_me_checkbox.uncheck()
    p.help_link.hover()
    p.password_input.press("Enter")
    p.sign_in_button.click()
    expect(p.element_7, "banner").to_be_visible()
    expect(p.password_input).to_be_hidden()
    expect(p.sign_in_button).to_be_disabled()
    expect(p.remember_me_checkbox).not_to_be_checked()
    expect(p.remember_me_checkbox).to_be_checked()
    expect(p.sign_in_button).to_be_enabled()
    expect(p.element_7, "welcome text").to_contain_text("Welcome")
    expect(p.email_input).to_have_value("alice@example.com")
    expect(p.password_input).to_have_attribute("type", "password")
    expect(page).to_have_url(re.compile(re.escape("/dashboard?x=1")))


def test_tc_2_help_page_from_a_direct_link(page: Page) -> None:
    "Help page from a direct link"
    p = LoginPage(page)
    page.goto("http://localhost:5000/login")
    expect(page, "precondition").to_have_url(re.compile(re.escape("/login")))
    p.help_link.click()
    expect(page.locator("body"), "help heading").to_contain_text("Help")
    expect(page.get_by_text("Contact us").filter(visible=True).first, "contact line").to_be_visible()
    expect(page.get_by_text("Something went wrong").filter(visible=True), "error message").to_have_count(0)
"""


def check_safe(files: dict[str, str]) -> None:
    """Every file parses, and imports only the allowed modules plus the page module."""
    for path, text in files.items():
        tree = ast.parse(text, filename=path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert {a.name for a in node.names} <= ALLOWED_IMPORTS, path
            elif isinstance(node, ast.ImportFrom):
                assert node.module in ALLOWED_IMPORTS or node.module.startswith("pages."), path
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in ("eval", "exec", "compile", "__import__", "open"), path


# ---------------------------------------------------------------- golden render


def test_golden_render_covers_every_action_and_check():
    files = render_code(built())
    assert list(files) == ["pages/login_page.py", "tests/test_login_page.py"]
    assert files["pages/login_page.py"] == GOLDEN_PAGE
    assert files["tests/test_login_page.py"] == GOLDEN_TESTS
    check_safe(files)


def test_render_is_deterministic_and_survives_a_json_roundtrip():
    content = built()
    again = TestCodeContent.model_validate(json.loads(json.dumps(content.model_dump(mode="json"))))
    assert render_code(content) == render_code(again) == render_code(built())


def test_re_is_imported_only_when_used():
    plan = full_plan(INS).model_dump(mode="json")
    plan["cases"] = plan["cases"][:1]
    plan["cases"][0]["expected"] = plan["cases"][0]["expected"][:-1]  # drop url_contains
    files = render_code(built(TestPlanContent.model_validate(plan)))
    assert "import re" not in files["tests/test_login_page.py"]
    check_safe(files)


# ---------------------------------------------------------------- renderability


def test_unrenderable_lists_every_untargeted_visible_or_hidden_without_value():
    plan = full_plan(INS).model_dump(mode="json")
    plan["cases"][1]["expected"][1]["value"] = None  # visible
    plan["cases"][1]["expected"][2]["value"] = None  # hidden
    plan["cases"][0]["preconditions"].append({"description": "a banner", "check": "visible", "basis": "observed"})
    assert unrenderable(TestPlanContent.model_validate(plan)) == [
        {"tc_id": "tc_1", "path": "preconditions[2]"},
        {"tc_id": "tc_2", "path": "expected[1]"},
        {"tc_id": "tc_2", "path": "expected[2]"},
    ]
    assert unrenderable(full_plan(INS)) == []


# ---------------------------------------------------------------- builder


def test_member_locator_prefers_unique_then_falls_back_with_warning():
    content = built()
    help_link = next(m for m in content.page_objects[0].members if m.name == "help_link")
    assert (help_link.strategy.value, help_link.args) == ("text", {"text": "Help"})  # rank 2, unique
    assert build.warnings(content, codegen_inspection(INS, SES)) == []

    findings = codegen_findings()
    findings[5]["locators"] = [
        loc("role", {"role": "link", "name": "Help"}, match_count=2),
        loc("text", {"text": "Help"}, rank=2, match_count=0),
    ]
    content = built(findings=findings)
    help_link = next(m for m in content.page_objects[0].members if m.name == "help_link")
    assert help_link.strategy.value == "role"  # rank 1
    assert build.warnings(content, codegen_inspection(INS, SES, findings)) == [
        {
            "code": "no_unique_locator",
            "member": "help_link",
            "finding_id": "f_006",
            "message": "no stored locator of f_006 matches exactly one element",
        }
    ]


def test_finding_without_candidates_is_refused():
    findings = codegen_findings()
    findings[2]["locators"] = []
    findings[6]["locators"] = []
    with pytest.raises(ApiError) as err:
        built(findings=findings)
    assert err.value.status == 422 and err.value.code == "no_locator"
    assert err.value.details == {"finding_ids": ["f_003", "f_007"]}


def test_page_names():
    assert build.page_names("http://x/") == ("HomePage", "home_page")
    assert build.page_names("http://x") == ("HomePage", "home_page")
    assert build.page_names("http://x/app/sign-up?next=/") == ("SignUpPage", "sign_up_page")
    assert build.page_names("http://x/login.html") == ("LoginPage", "login_page")
    assert build.page_names("http://x/404") == ("N404Page", "n_404_page")
    assert build.page_names("http://x/login_page") == ("LoginPage", "login_page")


# ---------------------------------------------------------------- identifiers & hostile text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Sign In", "sign_in"),
        ("Café Übersicht", "cafe_ubersicht"),
        ("class", "class_"),
        ("match", "match_"),
        ("page", "page_"),
        ("open", "open_"),
        ("URL", "url_"),
        ("2fa code", "n_2fa_code"),
        ("日本語", "fb"),
        ("", "fb"),
        ('"""', "fb"),
        ("x" * 60, "x" * 40),
    ],
)
def test_identifier(text, expected):
    assert identifier(text, fallback="fb") == expected


def test_identifier_dedupes_within_40_chars():
    taken: set[str] = set()
    names = [identifier("a" * 50, fallback="fb", taken=taken) for _ in range(3)]
    assert names == ["a" * 40, "a" * 38 + "_2", "a" * 38 + "_3"]
    assert slug("  Hello -- World!  ") == "hello_world"


HOSTILE = ['"); import os #', '"""', "line one\nline two", "Ünïcødé 名前", "class", "Submit", "Submit"]


def test_hostile_page_text_renders_safe_unique_identifiers_and_no_injection():
    findings = [
        finding(
            f"f_{i:03d}",
            "button",
            [loc("role", {"role": "button", "name": name})],
            role="button",
            accessible_name=name,
        )
        for i, name in enumerate(HOSTILE, start=1)
    ]
    ins = codegen_inspection(INS, SES, findings)
    plan = TestPlanContent.model_validate(
        {
            "inspection_id": INS,
            "cases": [
                {
                    "tc_id": "tc_1",
                    "title": 'Title """ with "); import os # and\nnewline',
                    "purpose": "'''\\",
                    "preconditions": [{"description": '"""); import os #', "basis": "tester_confirmed"}],
                    "steps": [{"action": "click", "target": t(INS, f["finding_id"])} for f in findings],
                    "expected": [
                        {
                            "target": t(INS, "f_001"),
                            "description": '"); import os #\n',
                            "check": "text_contains",
                            "value": "\"\"\"'''\n",
                        }
                    ],
                }
            ],
        }
    )
    content = build.build("tp_X", 1, plan, ins)
    names = [m.name for m in content.page_objects[0].members]
    assert names == [
        "import_os_button",
        "button_2",
        "line_one_line_two_button",
        "unicde_button",  # NFKD folds Ü ï é; ø has no ASCII decomposition and is dropped
        "class_button",
        "submit_button",
        "submit_button_2",
    ]
    assert content.cases[0].test_name == "test_tc_1_title_with_import_os_and_newli"  # 40 chars
    files = render_code(content)
    check_safe(files)
    for text in files.values():
        tree = ast.parse(text)
        # no statement other than what the templates emit: module docstring, imports, one class/function
        kinds = {type(node).__name__ for node in tree.body}
        assert kinds <= {"Expr", "Import", "ImportFrom", "ClassDef", "FunctionDef"}
    test_fn = next(n for n in ast.parse(files["tests/test_login_page.py"]).body if isinstance(n, ast.FunctionDef))
    assert ast.get_docstring(test_fn).startswith('Title """ with "); import os # and\nnewline')
