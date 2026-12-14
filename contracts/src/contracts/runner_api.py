"""Backend <-> Runner job API (AD-19).

The backend allocates every id and passes it as ``job_id`` (the ``ins_`` id for
inspections). The Runner writes the result to the exchange volume at
``out/{job_id}/result.json`` (an :class:`InspectionResult`), puts binary files
next to it (``screenshot.png``, ``crops/{finding_id}.png``) and writes the
``DONE`` marker last. Paths inside the result are relative to ``out/{job_id}/``;
the backend rewrites them relative to ``data/`` when it imports.

"Inspect current page" (Story 6.7) is an inspection job with ``current_page`` set: nothing is
loaded, and the result names the page's actual address. Page navigations the Runner blocks are
read with GET /blocked and allowed with POST /allow_origins.

A locator check (``vfy_`` job id, Story 6.4) follows the same protocol; its
``result.json`` is a :class:`LocatorCheckResult`. With ``current_page`` set (Story 6.8) nothing
is loaded: the locators are counted on the newest tab, and ``final_url`` is its address.

A test run (``run_`` job id, Story 7.1) also has an input folder: the backend first writes the
rendered files and ``manifest.json`` (a :class:`RunManifest`) to ``tests/{job_id}/``, never
changes them, and names the manifest's hash in the :class:`RunTestsRequest`. The Runner writes a
:class:`RunResult` to ``out/{job_id}/result.json``, with ``cases/{tc_id}.png`` and ``.zip`` next
to it, then ``DONE``.

A run may reuse the tester's manual login (``reuse_login``, Story 7.2): the Runner copies it from
the Session's inspection context in memory only. The backend asks with POST /has_login whether
there is one to copy; the login itself never crosses this API or the exchange volume.
"""

from typing import Literal

from pydantic import Field, model_validator

from contracts.models import Inspection, LocatorArgValue, LocatorStrategy, MemberCount, Model, UtcDatetime


class InspectRequest(Model):
    """POST /inspect, /reinspect and /inspect_current body."""

    job_id: str = Field(description="Backend-allocated ins_ id; also the out/ folder name")
    session_id: str = Field(description="Selects the Session's long-lived inspection context (AD-20)")
    url: str = Field(default="", description="The page to load; unused (empty) with current_page")
    allowed_origins: list[str] = Field(description="From gates.approved_origins(); others are aborted")
    load_timeout_ms: int = Field(default=30000, ge=1000)
    current_page: bool = Field(
        default=False, description="Inspect the newest open tab as it is, without navigating (Story 6.7)"
    )

    @model_validator(mode="after")
    def _url(self) -> "InspectRequest":
        if not self.current_page and not self.url:
            raise ValueError("url is required unless current_page is set")
        return self


class AllowOriginsRequest(Model):
    """POST /allow_origins body: replace the open context's allow-list between jobs."""

    session_id: str
    allowed_origins: list[str] = Field(description="From gates.approved_origins()")


class BlockedOrigins(Model):
    """Origins a top-level page navigation was blocked for; blocked subresources are not listed."""

    session_id: str
    origins: list[str] = Field(default_factory=list)


class LocatorToCheck(Model):
    """One page-object member's locator."""

    member: str
    strategy: LocatorStrategy
    args: dict[str, LocatorArgValue]


class VerifyLocatorsRequest(Model):
    """POST /verify_locators body: load `url` (or take the current page) and count each locator's matches."""

    job_id: str = Field(description="Backend-allocated vfy_ id; also the out/ folder name")
    session_id: str = Field(description="Selects the Session's long-lived inspection context (AD-20)")
    url: str = Field(default="", description="The page to load; unused (empty) with current_page")
    allowed_origins: list[str] = Field(description="From gates.approved_origins(); others are aborted")
    locators: list[LocatorToCheck] = Field(default_factory=list)
    load_timeout_ms: int = Field(default=30000, ge=1000)
    current_page: bool = Field(
        default=False, description="Count on the newest open tab as it is, without navigating (Story 6.8)"
    )

    @model_validator(mode="after")
    def _url(self) -> "VerifyLocatorsRequest":
        if not self.current_page and not self.url:
            raise ValueError("url is required unless current_page is set")
        return self


class CloseRequest(Model):
    """POST /close body: closes the Session's inspection context."""

    session_id: str


class JobAccepted(Model):
    """Response of POST /inspect, /reinspect and /verify_locators."""

    job_id: str
    queue_position: int = Field(ge=0)


class InspectionResult(Model):
    """Contents of out/{job_id}/result.json for an inspection job."""

    inspection: Inspection
    current_page: bool = Field(
        default=False, description="The page was not loaded by the job: the backend checks its origin before storing"
    )
    login_detected: bool = Field(default=False, description="Heuristic: password field / login redirect seen")


class LocatorCheckResult(Model):
    """Contents of out/{job_id}/result.json for a locator check."""

    job_id: str
    session_id: str
    final_url: str | None = None
    counts: list[MemberCount] = Field(default_factory=list)
    browser_ms: int = Field(ge=0)
    status: Literal["ok", "unreachable", "timeout", "runner_error"]
    reason: str | None = None


# ---------------------------------------------------------------- test runs (Story 7.1)


class ManifestCase(Model):
    """One test of a run: where it is, and what each of its lines does in plain words."""

    tc_id: str = Field(pattern=r"^tc_\d+$")
    test_name: str = Field(pattern=r"^test_[a-z0-9_]*$")
    file: str = Field(description="The test file, relative to tests/{run_id}/")
    lines: dict[int, str] = Field(default_factory=dict, description="Line number -> the step or check on it")


class RunManifest(Model):
    """tests/{run_id}/manifest.json: everything the Runner may execute, written once."""

    run_id: str
    session_id: str
    code_id: str
    version: int = Field(ge=1)
    content_sha256: str = Field(description="Hash of the approved test_code version")
    files: dict[str, str] = Field(description="Rendered file path -> SHA-256 of its bytes")
    allowed_origins: list[str]
    test_timeout_ms: int = Field(ge=1000)
    run_timeout_ms: int = Field(ge=1000)
    cases: list[ManifestCase] = Field(min_length=1)
    reuse_login: bool = Field(
        default=False, description="Start every test with a copy of the manual login of the Session's browser"
    )
    login_origins: list[str] = Field(
        default_factory=list, description="With reuse_login: the code's origins; the run needs a login for one"
    )


class RunTestsRequest(Model):
    """POST /run_tests body."""

    job_id: str = Field(description="Backend-allocated run_ id; also the tests/ and out/ folder name")
    session_id: str
    code_id: str
    version: int = Field(ge=1)
    content_sha256: str
    manifest_sha256: str = Field(description="SHA-256 of tests/{job_id}/manifest.json")
    test_timeout_ms: int = Field(ge=1000)
    run_timeout_ms: int = Field(ge=1000)
    reuse_login: bool = False


class LoginCheckRequest(Model):
    """POST /has_login body."""

    session_id: str
    origins: list[str] = Field(description="The origins the code opens")


class LoginCheck(Model):
    """Response of POST /has_login: whether the Session's inspection context holds a cookie or local
    storage for one of the origins. Nothing of their contents."""

    session_id: str
    available: bool


class RunJobState(Model):
    """GET /runs/{job_id}: whether the Runner still has the run queued or running."""

    job_id: str
    active: bool


class RunCase(Model):
    """One test's outcome. `screenshot` and `trace` are relative to out/{run_id}/ from the Runner,
    and relative to data/ once stored."""

    tc_id: str
    test_name: str
    status: Literal["passed", "failed", "error", "timeout"]
    duration_ms: int = Field(ge=0)
    failed_at: str | None = Field(default=None, description="The failing step or check, in plain words")
    message: str | None = None
    stack: str | None = None
    screenshot: str | None = Field(default=None, description="End-of-test screenshot")
    trace: str | None = Field(default=None, description="Playwright trace (.zip)")
    note: str | None = Field(default=None, description="Why evidence is missing, e.g. the test was killed")


class RunResult(Model):
    """out/{run_id}/result.json, and (with data/ paths) runs/{run_id}/run.json.

    A job the Runner refused has a `reason` and no cases; the backend lists every test as `error`."""

    run_id: str
    code_id: str
    version: int = Field(ge=1)
    content_sha256: str
    status: Literal["passed", "failed"]
    reason: str | None = Field(default=None, description="Why the run as a whole did not complete")
    cases: list[RunCase] = Field(default_factory=list)
    browser_ms: int = Field(ge=0, description="Runner browser time; never model time")
    started_at: UtcDatetime
    login_reused: bool = Field(
        default=False,
        exclude_if=lambda v: not v,  # absent when false, so older stored runs read the same
        description="The tests started with the tester's manual login, so they have no trace",
    )
