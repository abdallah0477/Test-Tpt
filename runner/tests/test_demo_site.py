"""Story 8.1: the demo site's two versions differ exactly as demo-site/README.md says."""

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app.extract import extract_findings
from app.locators import playwright_locator, verify

SITE = Path(__file__).parents[2] / "demo-site"
VERSIONS = ("original", "modified")

# (role, accessible name, id, data-testid) of every interactive element, in DOM order
USERNAME = ("textbox", "Username", "username", None)
PASSWORD = (None, "Password", "password", None)
ELEMENTS = {
    "original/login.html": [
        USERNAME,
        PASSWORD,
        ("checkbox", "Remember me", "remember", None),
        ("button", "Sign in", "login-btn", "login-submit"),
        ("link", "Forgot password?", None, None),
    ],
    "modified/login.html": [
        USERNAME,
        PASSWORD,
        ("checkbox", "Remember me on this device", "remember-device", None),
        ("checkbox", "Remember me for 30 days", "remember-30", None),
        ("button", "Log in", "login-btn", "signin-submit"),
    ],
    "original/success.html": [("link", "Log out", "logout", None)],
    "modified/success.html": [("link", "Sign out", "logout", None)],
}


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def site_url():
    assert SITE.is_dir(), f"demo site not found at {SITE}: run the tests with the whole repository present"
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(SITE)))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def load(page, url):
    page.set_viewport_size({"width": 1280, "height": 800})
    assert page.goto(url).status == 200
    findings, raw, stats = extract_findings(page)
    assert stats == {"errors": 0, "frames": 0}
    return findings, raw


def key(finding):
    return (finding.role, finding.accessible_name, finding.attributes.get("id"), finding.attributes.get("data-testid"))


@pytest.mark.parametrize("path", ELEMENTS)
def test_elements_match_the_table(page, site_url, path):
    findings, _ = load(page, f"{site_url}/{path}")
    assert [key(f) for f in findings] == ELEMENTS[path]
    assert {f.visibility.value for f in findings} == {"visible"}


def test_login_form_holds_the_elements(page, site_url):
    for version in VERSIONS:
        findings, _ = load(page, f"{site_url}/{version}/login.html")
        assert {f.container for f in findings} == {"form#login"}
        assert page.locator("form").count() == 1


def test_unchanged_fields_have_equal_fingerprints(page, site_url):
    original = load(page, f"{site_url}/original/login.html")[0]
    modified = load(page, f"{site_url}/modified/login.html")[0]
    for index in (0, 1):  # username, password
        assert original[index].fingerprint == modified[index].fingerprint


def test_new_checkboxes_differ_only_in_name_and_id(page, site_url):
    findings = load(page, f"{site_url}/modified/login.html")[0]
    first, second = (f.fingerprint.model_dump(exclude={"accessible_name", "label", "id"}) for f in findings[2:4])
    assert first == second


@pytest.mark.parametrize(
    ("path", "name"),
    [
        ("login.html", "Sign in"),  # changed
        ("login.html", "Remember me"),  # ambiguous
        ("login.html", "Forgot password?"),  # missing
        ("success.html", "Log out"),  # changed
    ],
)
def test_original_best_locator_finds_nothing_on_the_modified_page(page, site_url, path, name):
    findings, raw = load(page, f"{site_url}/original/{path}")
    finding, element = next((f, r) for f, r in zip(findings, raw, strict=True) if f.accessible_name == name)
    best = verify(page, finding, element["href"])[0]
    assert (best.rank, best.match_count) == (1, 1)

    load(page, f"{site_url}/modified/{path}")
    assert playwright_locator(page, best.strategy, best.args).count() == 0


@pytest.mark.parametrize(("version", "button", "logout"), [("original", "Sign in", "Log out"),
                                                          ("modified", "Log in", "Sign out")])  # fmt: skip
def test_login_and_logout(page, site_url, version, button, logout):
    login, success = f"{site_url}/{version}/login.html", f"{site_url}/{version}/success.html"
    page.goto(login)
    for username, password in (("student", "wrong"), ("someone", "Password123"), ("", "")):
        page.get_by_label("Username").fill(username)
        page.get_by_label("Password").fill(password)
        page.get_by_role("button", name=button).click()
        assert page.get_by_role("alert").inner_text() == "Invalid username or password."
        assert page.url == login

    page.get_by_label("Username").fill("student")
    page.get_by_label("Password").fill("Password123")
    page.get_by_role("button", name=button).click()
    page.wait_for_url(success)
    assert page.get_by_role("heading").inner_text() == "Welcome, student"

    page.get_by_role("link", name=logout).click()
    page.wait_for_url(login)
