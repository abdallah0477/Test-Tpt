"""Inspections: start, read, export, blobs, progress events, retry and re-inspect.

Stories 1.4, 1.7, 1.10, 1.11, 6.7. Credentials are never accepted, logged or stored:
URLs with a user/password part are rejected.
"""

import re
from urllib.parse import urlsplit

from contracts import BlockedOrigins, Inspection, SseEvent, is_id
from fastapi import APIRouter, Query, Response
from fastapi.responses import JSONResponse

from app.utils import gates, run_state, runner_client, store
from app.utils.errors import ApiError
from app.utils.events import event_response
from app.v1.inspection import jobs
from app.v1.inspection.schemas import (
    ApproveOriginRequest,
    InspectCurrentRequest,
    InspectionStarted,
    ReinspectRequest,
    StartInspectionRequest,
)

router = APIRouter(prefix="/api/v1/inspection", tags=["inspection"])

MAX_URL_LENGTH = 2048
_FINDING_ID = re.compile(r"^f_\d{3,}$")
_SSE_RESPONSES = {200: {"description": "SSE stream of SseEvent", "content": {"text/event-stream": {}}}}
_PNG = {200: {"description": "PNG image", "content": {"image/png": {}}}}


def _valid_url(raw: str) -> str:
    url = raw.strip()
    if not url or len(url) > MAX_URL_LENGTH:
        raise ApiError(422, "invalid_url", "enter an http or https URL")
    try:
        gates.origin_of(url)
        parts = urlsplit(url)
    except ValueError as exc:
        raise ApiError(422, "invalid_url", "enter a valid http or https URL with a host") from exc
    if parts.username is not None or parts.password is not None:
        raise ApiError(
            422, "invalid_url", "URLs with a user name or password are not accepted; sign in by hand in the browser"
        )
    if any(c.isspace() for c in url):
        raise ApiError(422, "invalid_url", "the URL contains spaces")
    return url


def _require_session(session_id: str) -> None:
    if not is_id(session_id, "ses") or not store.exists(f"sessions/{session_id}/session.json"):
        raise ApiError(404, "session_not_found", f"session {session_id} does not exist")


def _get(inspection_id: str) -> Inspection:
    inspection = jobs.load(inspection_id) if is_id(inspection_id, "ins") else None
    if inspection is None:
        raise ApiError(404, "inspection_not_found", f"inspection {inspection_id} is not stored")
    return inspection


def _latest(session_id: str) -> Inspection | None:
    """Latest stored Inspection of a Session (ins_ ids sort by creation time)."""
    for name in reversed(store.list_dir("inspections")):
        if is_id(name, "ins"):
            inspection = jobs.load(name)
            if inspection is not None and inspection.session_id == session_id:
                return inspection
    return None


@router.post("", response_model=InspectionStarted, status_code=202)
async def start_inspection(body: StartInspectionRequest) -> InspectionStarted:
    """Validate the URL, record G0 for its origin and send the job to the Runner."""
    url = _valid_url(body.url)
    _require_session(body.session_id)
    run_state.require_idle()
    return await jobs.start_new(body.session_id, url)


@router.get("/current", response_model=Inspection)
def current_inspection(session_id: str = Query()) -> Inspection:
    _require_session(session_id)
    inspection = _latest(session_id)
    if inspection is None:
        raise ApiError(404, "inspection_not_found", "this session has no stored inspection yet")
    return inspection


@router.post("/reinspect", response_model=InspectionStarted, status_code=202)
async def reinspect(body: ReinspectRequest) -> InspectionStarted:
    """Inspect again in the Session's long-lived context, e.g. after a manual login (Story 1.11)."""
    _require_session(body.session_id)
    run_state.require_idle()
    last = _latest(body.session_id)
    if last is None:
        raise ApiError(409, "no_inspection", "start an inspection before re-inspecting")
    return await jobs.start(body.session_id, last.requested_url, reinspect=True)


@router.post("/inspect-current", response_model=InspectionStarted, status_code=202)
async def inspect_current(body: InspectCurrentRequest) -> InspectionStarted:
    """A new Inspection of the page the Runner browser shows now, without reloading it (Story 6.7).

    A page of an unapproved origin stores nothing: the job fails with `origin_not_approved`.
    """
    _require_session(body.session_id)
    run_state.require_idle()
    if _latest(body.session_id) is None:
        raise ApiError(409, "no_inspection", "inspect a URL first to open the browser")
    return await jobs.start_current(body.session_id)


async def _blocked(session_id: str) -> list[str]:
    try:
        origins = await runner_client.blocked_origins(session_id)
    except runner_client.RunnerError:
        return []  # the header already shows that the Runner is down
    approved = gates.approved_origins(session_id)
    return [o for o in origins if o not in approved]


@router.get("/blocked", response_model=BlockedOrigins)
async def blocked_origins(session_id: str = Query()) -> BlockedOrigins:
    """Origins the browser was stopped from navigating to; blocked subresources are not listed."""
    _require_session(session_id)
    return BlockedOrigins(session_id=session_id, origins=await _blocked(session_id))


@router.post("/approve-origin", response_model=BlockedOrigins)
async def approve_origin(body: ApproveOriginRequest) -> BlockedOrigins:
    """Record G0 for a blocked origin and allow it in the open browser; the tester then navigates again.

    Returns the origins still blocked.
    """
    _require_session(body.session_id)
    try:
        listed = await runner_client.blocked_origins(body.session_id)
    except runner_client.RunnerError as exc:
        raise ApiError(503, "runner_unavailable", "the Runner is not reachable") from exc
    if body.origin not in listed:
        raise ApiError(409, "origin_not_blocked", f"the browser was not blocked from {body.origin}")
    if body.origin not in gates.approved_origins(body.session_id):
        gates.record("G0", body.session_id, origin=body.origin)
    try:
        await runner_client.allow_origins(body.session_id)
    except runner_client.RunnerError as exc:
        raise ApiError(503, "runner_unavailable", "approved, but the open browser could not be told") from exc
    return BlockedOrigins(session_id=body.session_id, origins=await _blocked(body.session_id))


@router.get("/events/{job_id}", response_model=SseEvent, responses=_SSE_RESPONSES)
async def inspection_events(job_id: str):
    """Progress of one job: job_queued / job_progress from the Runner, then job_done or job_failed."""
    if not is_id(job_id, "ins"):
        raise ApiError(404, "job_not_found", f"unknown job {job_id}")
    running = jobs.job(job_id)
    if running is not None:
        return event_response(jobs.events(running))
    if jobs.load(job_id) is None:
        raise ApiError(404, "job_not_found", f"unknown job {job_id}")

    async def stored():
        yield jobs.final_event(job_id)

    return event_response(stored())


@router.get("/{inspection_id}", response_model=Inspection)
def get_inspection(inspection_id: str) -> Inspection:
    return _get(inspection_id)


@router.get("/{inspection_id}/export", response_model=Inspection)
def export_inspection(inspection_id: str) -> JSONResponse:
    inspection = _get(inspection_id)
    return JSONResponse(
        content=inspection.model_dump(mode="json"),
        headers={"Content-Disposition": f'attachment; filename="{inspection_id}.json"'},
    )


@router.get("/{inspection_id}/screenshot", response_class=Response, responses=_PNG)
def screenshot(inspection_id: str) -> Response:
    inspection = _get(inspection_id)
    if not inspection.screenshot:
        raise ApiError(404, "screenshot_not_found", "this inspection has no screenshot")
    return Response(content=store.read_bytes(inspection.screenshot), media_type="image/png")


@router.get("/{inspection_id}/crops/{finding_id}", response_class=Response, responses=_PNG)
def crop(inspection_id: str, finding_id: str) -> Response:
    inspection = _get(inspection_id)
    finding = next((f for f in inspection.findings if f.finding_id == finding_id), None)
    if not _FINDING_ID.match(finding_id) or finding is None or not finding.crop:
        raise ApiError(404, "crop_not_found", f"no crop for {finding_id}")
    return Response(content=store.read_bytes(finding.crop), media_type="image/png")


@router.post("/{inspection_id}/retry", response_model=InspectionStarted, status_code=202)
async def retry(inspection_id: str) -> InspectionStarted:
    """A new Inspection of the same URL in the same Session (Story 1.10); the old one is unchanged."""
    previous = _get(inspection_id)
    run_state.require_idle()
    return await jobs.start(previous.session_id, previous.requested_url)
