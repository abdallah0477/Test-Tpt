"""Test design (Story 5.1): a grounded test plan draft, stored as version 1.

Flow: POST /plans {session_id} -> {job_id} -> SSE /events/{job_id}
-> job_done.data {result_kind "test_plan", result_id tp_id, result_version 1, response_id}
-> GET /plans/{tp_id}

v1/test_design is the only writer of artifacts/test_plan/ (store.append_version, AD-4, AD-5).
It reads the Session and Inspection through utils/context and never writes session.json.
A vague goal is refused (409 needs_clarification) instead of guessed: the client asks the
clarification question through /api/v1/assistant/clarify, as for the Scope summary.
"""

from contracts import (
    Basis,
    DoneData,
    SseEvent,
    TestPlanContent,
    VersionRef,
    is_id,
    new_id,
)
from fastapi import APIRouter, Query

from app.utils import agent_loop, confidence, context, jobs, model_client, store
from app.utils.agent_loop import LoopScope
from app.utils.errors import ApiError
from app.utils.events import event_response
from app.v1.test_design import plan, prompts
from app.v1.test_design.schemas import PlanDraft, PlanJob, PlanRequest, TestPlanSummary, TestPlanVersion

router = APIRouter(prefix="/api/v1/test_design", tags=["test_design"])

FEATURE = "test_design"
KIND = "test_plan"
_SSE = {200: {"description": "SSE stream of SseEvent", "content": {"text/event-stream": {}}}}


async def _require_model() -> None:
    """503 when the model runtime is known to be down (re-probed once)."""
    status = model_client.status()
    if status.reachable or status.error is None:
        return
    status = await model_client.startup()
    if not status.reachable:
        raise ApiError(503, "model_unavailable", status.error or "the model runtime is not reachable")


def _version(tp_id: str, version: int | None = None) -> TestPlanVersion:
    if not is_id(tp_id, "tp") or not store.list_versions(KIND, tp_id):
        raise ApiError(404, "test_plan_not_found", f"test plan {tp_id} is not stored")
    versions = store.list_versions(KIND, tp_id)
    if version is not None and version not in versions:
        raise ApiError(404, "version_not_found", f"test plan {tp_id} has no version {version}")
    envelope = store.read_version(KIND, tp_id, version)
    return TestPlanVersion(
        tp_id=envelope.id,
        version=envelope.version,
        versions=versions,
        session_id=envelope.session_id,
        created_at=envelope.created_at,
        created_by=envelope.created_by,
        derived_from=envelope.derived_from,
        restored_from=envelope.restored_from,
        content_sha256=envelope.content_sha256,
        content=TestPlanContent.model_validate(envelope.content),
    )


def _summary(stored: TestPlanVersion) -> TestPlanSummary:
    content = stored.content
    items = [x for c in content.cases for x in (*c.preconditions, *c.expected)]
    return TestPlanSummary(
        tp_id=stored.tp_id,
        latest_version=stored.version,
        created_at=stored.created_at,
        inspection_id=content.inspection_id,
        goal=content.goal,
        case_count=len(content.cases),
        assumption_count=sum(1 for x in items if x.basis is Basis.assumption),
    )


@router.post("/plans", response_model=PlanJob, status_code=202)
async def create_plan(body: PlanRequest) -> PlanJob:
    """Suggest test cases for the Scope and goal; the validated draft is stored as version 1."""
    session = context.load_session(body.session_id)
    inspection = context.context_inspection(session)
    if inspection is None:
        raise ApiError(409, "no_inspection", "inspect a page first")
    if not session.scope.refs or session.scope.inspection_id != inspection.inspection_id:
        raise ApiError(409, "scope_empty", "select Findings into the Scope first")
    report = confidence.compute(session, inspection)
    skipped_last = bool(session.clarification) and session.clarification[-1].skipped
    if not report.actionable and not skipped_last:
        raise ApiError(
            409,
            "needs_clarification",
            "the Testing goal is not clear enough to design tests; answer or skip a clarification question first",
            {"confidence": report.score, "threshold": report.threshold},
        )
    await _require_model()
    scope = LoopScope(inspection, refs=list(session.scope.refs))

    async def runner(job: jobs.Job) -> DoneData:
        result = await agent_loop.run(
            FEATURE,
            PlanDraft,
            prompts.plan_parts(session, list(scope.in_scope().values()), inspection),
            scope,
            session_id=session.session_id,
            mode="test_plan",
            check=plan.check_draft(scope),
            response_id=job.job_id,
            progress=job.progress,
        )
        response = result.response
        draft = result.output if isinstance(result.output, PlanDraft) else None
        if draft is None or not draft.cases:
            raise jobs.JobError(
                "no_valid_cases",
                response.withheld_notice or "no test case passed validation",
                {"response_id": response.response_id, "errors": response.validation.errors},
            )
        content = plan.build_content(draft, inspection, session.current_goal)
        envelope = store.append_version(
            KIND,
            new_id("tp"),
            content,
            session_id=session.session_id,
            created_by="assistant",
            derived_from=[VersionRef(kind="inspection", id=inspection.inspection_id, version=1)],
        )
        return DoneData(
            result_kind=KIND,
            result_id=envelope.id,
            result_version=envelope.version,
            response_id=response.response_id,
        )

    job = jobs.start(agent_loop.allocate_response_id(), session.session_id, runner)
    return PlanJob(job_id=job.job_id, confidence=report.score)


@router.get("/events/{job_id}", response_model=SseEvent, responses=_SSE)
async def plan_events(job_id: str):
    running = jobs.job(job_id) if is_id(job_id, "resp") else None
    if running is None:
        raise ApiError(404, "job_not_found", f"unknown test design job {job_id}")
    return event_response(jobs.events(running))


@router.get("/plans", response_model=list[TestPlanSummary])
def list_plans(session_id: str = Query()) -> list[TestPlanSummary]:
    """The Session's test plans, oldest first, each with its latest version."""
    context.load_session(session_id)
    found = []
    for tp_id in store.list_dir(f"artifacts/{KIND}"):
        if is_id(tp_id, "tp") and store.list_versions(KIND, tp_id):
            stored = _version(tp_id)
            if stored.session_id == session_id:
                found.append(_summary(stored))
    return found


@router.get("/plans/{tp_id}", response_model=TestPlanVersion)
def get_plan(tp_id: str, version: int | None = Query(default=None, ge=1)) -> TestPlanVersion:
    """The latest version of a test plan, or `?version=n`."""
    return _version(tp_id, version)
