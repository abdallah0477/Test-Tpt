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
"""

from typing import Literal

from pydantic import Field, model_validator

from contracts.models import Inspection, LocatorArgValue, LocatorStrategy, MemberCount, Model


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
