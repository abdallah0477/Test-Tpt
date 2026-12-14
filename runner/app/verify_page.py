"""One locator check (Story 6.4): load the page as inspection does, then count each locator.

With `current_page` (Story 6.8) nothing is loaded or reloaded: the locators are counted on the
tab as the tester left it, and `final_url` is its address.

Runs inside the worker thread only (Playwright sync API). Nothing on the page is clicked,
filled or otherwise acted on; the locators are built by the same `playwright_locator()` the
Inspection used.

Status:
- unreachable: navigation failed (DNS, connection refused, blocked origin ...), or the current
               tab shows no web page of an approved origin; no counts.
- timeout:     the page did not finish loading within load_timeout_ms (no counts), or the job
               ran out of time while counting (the counts so far).
- ok:          the page loaded and every locator was counted.
"""

import time
from typing import Any

from contracts import LocatorCheckResult, LocatorToCheck, MemberCount
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from app import locators
from app.inspect_page import NETWORK_IDLE_MS, Emit, JobDeadline, SessionState, origin_of, unreachable_reason


def verify_page(
    page: Any,
    *,
    job_id: str,
    session_id: str,
    url: str,
    to_check: list[LocatorToCheck],
    load_timeout_ms: int,
    state: SessionState,
    emit: Emit,
    deadline: JobDeadline,
    current_page: bool = False,
) -> LocatorCheckResult:
    started = time.monotonic()
    counts: list[MemberCount] = []

    def result(status: str, final_url: str | None, reason: str | None = None) -> LocatorCheckResult:
        return LocatorCheckResult(
            job_id=job_id,
            session_id=session_id,
            final_url=final_url,
            counts=counts,
            browser_ms=int((time.monotonic() - started) * 1000),
            status=status,
            reason=reason,
        )

    emit("load", "Reading the current page" if current_page else f"Loading {url}")
    state.blocked.clear()
    try:
        if current_page:
            page.wait_for_load_state("load", timeout=load_timeout_ms)  # e.g. a form was just submitted by hand
        else:
            page.goto(url, wait_until="load", timeout=load_timeout_ms)
    except PlaywrightTimeoutError:
        try:
            page.evaluate("window.stop()")
        except PlaywrightError:
            pass
        reason = f"The page did not finish loading within {load_timeout_ms} ms (inspection.load_timeout_ms)."
        return result("timeout", page.url, reason)
    except PlaywrightError as error:
        emit("load", "Page unreachable")
        return result("unreachable", None, unreachable_reason(error, state))
    try:
        page.wait_for_load_state("networkidle", timeout=NETWORK_IDLE_MS)
    except PlaywrightTimeoutError:
        pass  # pages that keep polling never go idle; "load" already fired
    final_url = page.url
    if current_page:
        origin = origin_of(final_url)
        if origin is None:
            reason = (
                "The newest tab shows no web page (it is empty, or shows a browser error). "
                "Go to the page you want in the browser and verify again."
            )
            return result("unreachable", None, reason)
        if origin not in state.allowed:
            state.blocked_pages[origin] = None
            reason = f"The current page is on {origin}, which is not an approved origin."
            return result("unreachable", final_url, reason)
    if state.blocked:
        emit("load", f"Blocked {len(state.blocked)} request(s) to unapproved origins")

    emit("locators", f"Counting {len(to_check)} locator(s)")
    for item in to_check:
        if deadline.expired():
            reason = f"The job time limit was reached: {len(counts)} of {len(to_check)} locators were counted."
            return result("timeout", final_url, reason)
        try:
            found = locators.playwright_locator(page, item.strategy, item.args).count()
        except Exception:  # e.g. a selector the engine rejects: treat as matching nothing
            found = 0
        counts.append(MemberCount(member=item.member, match_count=found))
    emit("locators", f"Counted {len(counts)} locator(s)")
    return result("ok", final_url)
