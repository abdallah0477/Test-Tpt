"""Test execution (Story 7.1): approve a code version to run (G3), run it, read the results.

POST /approve {code_id, version, content_sha256} -> G3 Approval of exactly that version
POST /approve-rerun (same body)          -> G4 Approval: one more run of a version that has run (Story 7.4)
POST /runs {code_id, version, reuse_login, tc_ids} -> 202 {run_id, job_id}; 403 unless every gate is met;
                                             409 no_login when reuse_login finds nothing to copy;
                                             422 for unknown or empty tc_ids, or a partial first run
GET  /approvals?code_id=&version=         -> that version's G3, and whether a G4 is unused (Story 7.5)
GET  /runs?code_id=&version=              -> that version's runs, oldest first
GET  /runs/{run_id}                       -> one run: running, or finished with its result
GET  /runs/{run_id}/cases/{tc_id}/screenshot | trace   -> one test's evidence
POST /runs/{run_id}/feedback {tc_id, text} -> a comment on one finished test (Story 7.3); GET lists them
GET  /events/{job_id}                     -> SSE; job_done.data {result_kind "run", result_id run_id}

No model call. v1/execution is the only writer of data/runs/ (AD-4).
"""

from contracts import Approval, Gate, RunCase, RunFeedback, SseEvent, VersionEnvelope, VersionRef, is_id
from fastapi import APIRouter, Query, Response

from app.utils import gates, jobs, store
from app.utils.errors import ApiError
from app.utils.events import event_response
from app.v1.execution import runs
from app.v1.execution.schemas import (
    ApproveRunRequest,
    FeedbackRequest,
    Run,
    RunStarted,
    StartRunRequest,
    VersionApprovals,
)

router = APIRouter(prefix="/api/v1/execution", tags=["execution"])

KIND = "test_code"


def _envelope(code_id: str, version: int | None = None) -> VersionEnvelope:
    """One stored code version (latest when None); 404 when unknown."""
    if not is_id(code_id, "code") or not store.list_versions(KIND, code_id):
        raise ApiError(404, "test_code_not_found", f"test code {code_id} is not stored")
    if version is not None and version not in store.list_versions(KIND, code_id):
        raise ApiError(404, "version_not_found", f"test code {code_id} has no version {version}")
    return store.read_version(KIND, code_id, version)


def _reviewed(body: ApproveRunRequest) -> VersionEnvelope:
    """The version a G3 or G4 is asked for: stored, with the hash the tester reviewed and with G2."""
    envelope = _envelope(body.code_id, body.version)
    if body.content_sha256 != envelope.content_sha256:
        raise ApiError(409, "content_mismatch", "content_sha256 does not match the stored version")
    if not gates.approved_version(envelope.session_id, Gate.G2, envelope):
        raise ApiError(409, "code_not_approved", "approve the code (G2) before approving it to run")
    return envelope


def _approve(gate: Gate, envelope: VersionEnvelope) -> Approval:
    return gates.record(
        gate,
        envelope.session_id,
        target=VersionRef(kind=KIND, id=envelope.id, version=envelope.version),
        content_sha256=envelope.content_sha256,
    )


@router.post("/approve", response_model=Approval)
def approve_run(body: ApproveRunRequest) -> Approval:
    """Record a G3 Approval of any version with G2 and the hash the tester reviewed."""
    return _approve(Gate.G3, _reviewed(body))


@router.post("/approve-rerun", response_model=Approval)
def approve_rerun(body: ApproveRunRequest) -> Approval:
    """Record a G4 Approval: one more run of a version that has already run."""
    envelope = _reviewed(body)
    run_count = len(runs.run_ids(envelope.id, envelope.version))
    if not run_count:
        raise ApiError(409, "not_run_yet", "this version has not run yet, so there is nothing to rerun")
    if gates.unused_rerun(envelope, run_count):
        raise ApiError(409, "rerun_already_approved", "a rerun of this version is already approved")
    return _approve(Gate.G4, envelope)


@router.get("/approvals", response_model=VersionApprovals)
def version_approvals(code_id: str = Query(), version: int = Query(ge=1)) -> VersionApprovals:
    """Read only: nothing is recorded. The gates are still checked when a run is started."""
    envelope = _envelope(code_id, version)
    run_count = len(runs.run_ids(code_id, version))
    return VersionApprovals(
        approved=gates.approved_version(envelope.session_id, Gate.G3, envelope),
        # before the first run there is nothing to rerun, so no G4 to report
        rerun_approved=run_count > 0 and gates.unused_rerun(envelope, run_count),
    )


@router.post("/runs", response_model=RunStarted, status_code=202)
async def start_run(body: StartRunRequest) -> RunStarted:
    """Run an approved version in the Runner's visible browser."""
    return await runs.start(_envelope(body.code_id, body.version), body.reuse_login, body.tc_ids)


def _run(run_id: str) -> Run:
    request = runs.load_request(run_id) if is_id(run_id, "run") else None
    if request is None:
        raise ApiError(404, "run_not_found", f"run {run_id} is not stored")
    result = runs.load_result(run_id)
    return Run(
        run_id=run_id,
        code_id=request["code_id"],
        version=request["version"],
        state="running" if result is None else "finished",
        result=result,
    )


@router.get("/runs", response_model=list[Run])
def list_runs(code_id: str = Query(), version: int = Query(ge=1)) -> list[Run]:
    _envelope(code_id, version)
    return [_run(run_id) for run_id in runs.run_ids(code_id, version)]


@router.get("/runs/{run_id}", response_model=Run)
def get_run(run_id: str) -> Run:
    return _run(run_id)


def _case(run_id: str, tc_id: str) -> RunCase:
    result = _run(run_id).result
    case = None if result is None else next((c for c in result.cases if c.tc_id == tc_id), None)
    if case is None:
        raise ApiError(404, "case_not_found", f"run {run_id} has no result for {tc_id}")
    return case


def _feedback_path(run_id: str) -> str:
    return f"{runs.run_dir(run_id)}/feedback.jsonl"


@router.post("/runs/{run_id}/feedback", response_model=RunFeedback)
def add_feedback(run_id: str, body: FeedbackRequest) -> RunFeedback:
    """Append a comment on one finished test. Nothing else changes: a revision is asked for separately."""
    _case(run_id, body.tc_id)
    text = body.text.strip()
    if not text:
        raise ApiError(422, "invalid_feedback", "the feedback must not be empty")
    feedback = RunFeedback(tc_id=body.tc_id, text=text)
    store.append_jsonl(_feedback_path(run_id), feedback)
    return feedback


@router.get("/runs/{run_id}/feedback", response_model=list[RunFeedback])
def list_feedback(run_id: str) -> list[RunFeedback]:
    """Every comment on this run's tests, oldest first."""
    _run(run_id)
    return [RunFeedback.model_validate(line) for line in store.read_jsonl(_feedback_path(run_id))]


def _blob(path: str | None, what: str, media_type: str, headers: dict | None = None) -> Response:
    if not path:
        raise ApiError(404, f"{what}_not_found", f"this test has no {what}")
    return Response(content=store.read_bytes(path), media_type=media_type, headers=headers)


@router.get(
    "/runs/{run_id}/cases/{tc_id}/screenshot",
    response_class=Response,
    responses={200: {"description": "PNG image", "content": {"image/png": {}}}},
)
def screenshot(run_id: str, tc_id: str) -> Response:
    return _blob(_case(run_id, tc_id).screenshot, "screenshot", "image/png")


@router.get(
    "/runs/{run_id}/cases/{tc_id}/trace",
    response_class=Response,
    responses={200: {"description": "Playwright trace", "content": {"application/zip": {}}}},
)
def trace(run_id: str, tc_id: str) -> Response:
    headers = {"Content-Disposition": f'attachment; filename="{run_id}_{tc_id}.zip"'}
    return _blob(_case(run_id, tc_id).trace, "trace", "application/zip", headers)


@router.get(
    "/events/{job_id}",
    response_model=SseEvent,
    responses={200: {"content": {"text/event-stream": {}}, "description": "SSE stream of contracts SseEvent"}},
)
async def run_events(job_id: str):
    running = jobs.job(job_id) if is_id(job_id, "run") else None
    if running is None:
        raise ApiError(404, "job_not_found", f"unknown execution job {job_id}")
    return event_response(jobs.events(running))
