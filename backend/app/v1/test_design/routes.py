"""Test design (Story 5.1): a grounded test plan draft, stored as version 1.
Editing (Story 5.2): PUT /plans/{tp_id} replaces the whole content; every edit is a new version.

Flow: POST /plans {session_id} -> {job_id} -> SSE /events/{job_id}
-> job_done.data {result_kind "test_plan", result_id tp_id, result_version 1, response_id}
-> GET /plans/{tp_id} -> PUT /plans/{tp_id} {cases: [...]} (If-Match: <version>) -> vN+1

v1/test_design is the only writer of artifacts/test_plan/ (store.append_version, AD-4, AD-5).
It reads the Session and Inspection through utils/context and never writes session.json.

A Session with a page list gets one plan across those pages (Story 6.7): each page's Scope is
checked against its own Inspection. If the Findings don't fit the model's context, draft and
clarify are refused (409 findings_over_budget) instead of leaving some out.
A vague goal is refused (409 needs_clarification) instead of guessed: the client asks the
clarification question through /api/v1/assistant/clarify, as for the Scope summary.

Revision (Story 7.3): POST /plans/{tp_id}/revise {run_id, tc_id} (needs feedback on that test) -> {job_id}
-> SSE -> job_done {result_kind "proposal", response_id} -> GET /plans/{tp_id}/proposals
-> POST /plans/{tp_id}/proposals/{response_id}/accept (If-Match: <version>) -> vN+1 (needs G1 again) | .../discard
The run and its feedback are only read (v1/execution writes them).

Plan clarification (Stories 5.3, 6.2): POST /plans/{tp_id}/clarify -> {job_id} -> SSE /events/{job_id}
-> open assumption left: job_done {result_kind "clarification", response_id} (model-phrased)
   -> POST /plans/{tp_id}/clarification {response_id} stores the turn (reason "assumption")
-> else an unrenderable check (code_render.unrenderable): job_done {result_kind "clarification_turn",
   result_id clr_id}; the turn (reason "not_renderable", code-built question) is already stored, no model call
-> POST /plans/{tp_id}/clarification/{clr_id}/answer {text} -> vN+1 (needs G1 again) | .../skip
"""

from contracts import (
    Approval,
    AssistantResponse,
    Basis,
    DoneData,
    FindingRef,
    Gate,
    Inspection,
    PlanClarificationTurn,
    PlanProposal,
    RunCase,
    RunFeedback,
    RunResult,
    SseEvent,
    TestCodeContent,
    TestPlanContent,
    VersionEnvelope,
    VersionRef,
    content_sha256,
    is_id,
    new_id,
)
from fastapi import APIRouter, Header, Query

from app.utils import agent_loop, confidence, context, gates, jobs, model_client, prompting, store
from app.utils.agent_loop import LoopScope
from app.utils.code_render import unrenderable
from app.utils.config import get_config
from app.utils.errors import ApiError
from app.utils.events import event_response
from app.v1.test_design import plan, prompts, revise
from app.v1.test_design.schemas import (
    ApprovePlanRequest,
    ClarificationAnswerRequest,
    ClarifyResponseRequest,
    EditPlanRequest,
    PlanClarificationOutput,
    PlanDraft,
    PlanJob,
    PlanRequest,
    ReviseRequest,
    RevisionDraft,
    TestPlanEditResult,
    TestPlanSummary,
    TestPlanVersion,
)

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


def _plan_inspections(content: TestPlanContent) -> list[Inspection]:
    """The stored Inspections of a plan's pages, start page first."""
    return [Inspection.model_validate(store.read_json(context.inspection_path(i))) for i in content.inspection_ids]


def _inspection_refs(inspections: list[Inspection]) -> list[VersionRef]:
    return [VersionRef(kind="inspection", id=i.inspection_id, version=1) for i in inspections]


def _require_fits(parts: prompting.PromptParts) -> None:
    """409 when the Findings don't fit the prompt budget: nothing is left out silently."""
    settings = get_config().models.assistant
    _, budget = prompting.build_messages(parts, settings.num_ctx, settings.num_predict)
    if budget.findings_omitted:
        raise ApiError(
            409,
            "findings_over_budget",
            f"{budget.findings_omitted} of {len(parts.findings)} Findings don't fit the model's context window; "
            "narrow the Scope (of a page) and try again",
            {"omitted": budget.findings_omitted, "included": budget.findings_included},
        )


def _clarify_scope(session_id: str, content: TestPlanContent) -> LoopScope:
    """What a plan question may cite: each plan page's current Scope, plus every Finding the plan targets."""
    session = context.load_session(session_id) if store.exists(context.session_path(session_id)) else None
    scopes = (session.pages or [session.scope]) if session else []
    chosen = {p.inspection_id: p.refs for p in scopes if p.inspection_id}
    targeted = [
        x.target for c in content.cases for x in (*c.preconditions, *c.steps, *c.expected) if x.target is not None
    ]

    def page(inspection: Inspection) -> LoopScope:
        refs: list[FindingRef] = list(chosen.get(inspection.inspection_id, []))
        refs += [r for r in targeted if r.inspection_id == inspection.inspection_id and r not in refs]
        return LoopScope(inspection, refs=refs, only=True)

    first, *others = [page(i) for i in _plan_inspections(content)]
    first.more = others
    return first


def _version(tp_id: str, version: int | None = None) -> TestPlanVersion:
    if not is_id(tp_id, "tp") or not store.list_versions(KIND, tp_id):
        raise ApiError(404, "test_plan_not_found", f"test plan {tp_id} is not stored")
    versions = store.list_versions(KIND, tp_id)
    if version is not None and version not in versions:
        raise ApiError(404, "version_not_found", f"test plan {tp_id} has no version {version}")
    return TestPlanVersion(**_fields(store.read_version(KIND, tp_id, version), versions))


def _fields(envelope: VersionEnvelope, versions: list[int]) -> dict:
    """The TestPlanVersion fields of one stored version, including its derived read-only ones."""
    content = TestPlanContent.model_validate(envelope.content)
    return {
        "tp_id": envelope.id,
        "version": envelope.version,
        "versions": versions,
        "session_id": envelope.session_id,
        "created_at": envelope.created_at,
        "created_by": envelope.created_by,
        "derived_from": envelope.derived_from,
        "restored_from": envelope.restored_from,
        "content_sha256": envelope.content_sha256,
        "content": content,
        "approved": _approved(envelope),
        "unrenderable": unrenderable(content),
    }


def _approved(envelope: VersionEnvelope) -> bool:
    """A G1 approval for exactly this tp_id, version and hash."""
    target = VersionRef(kind=KIND, id=envelope.id, version=envelope.version)
    return any(
        a.gate is Gate.G1 and a.target == target and a.content_sha256 == envelope.content_sha256
        for a in gates.approvals(envelope.session_id)
    )


def _summary(stored: TestPlanVersion) -> TestPlanSummary:
    content = stored.content
    items = [x for c in content.cases for x in (*c.preconditions, *c.expected)]
    return TestPlanSummary(
        tp_id=stored.tp_id,
        latest_version=stored.version,
        created_at=stored.created_at,
        inspection_id=content.inspection_id,
        more_inspection_ids=content.more_inspection_ids,
        goal=content.goal,
        case_count=len(content.cases),
        assumption_count=sum(1 for x in items if x.basis is Basis.assumption),
    )


@router.post("/plans", response_model=PlanJob, status_code=202)
async def create_plan(body: PlanRequest) -> PlanJob:
    """Suggest test cases for the page list (or the single Scope) and goal; stored as version 1."""
    session = context.load_session(body.session_id)
    if session.pages:
        inspections = context.page_inspections(session)
        first, *others = [LoopScope(i, refs=list(p.refs)) for i, p in zip(inspections, session.pages, strict=True)]
        first.more = others
        scope = first
    else:
        inspection = context.context_inspection(session)
        if inspection is None:
            raise ApiError(409, "no_inspection", "inspect a page first")
        if not session.scope.refs or session.scope.inspection_id != inspection.inspection_id:
            raise ApiError(409, "scope_empty", "select Findings into the Scope first")
        inspections = [inspection]
        scope = LoopScope(inspection, refs=list(session.scope.refs))
    inspection = scope.inspection
    report = confidence.compute(session, inspection, inspections)
    skipped_last = bool(session.clarification) and session.clarification[-1].skipped
    if not report.actionable and not skipped_last:
        raise ApiError(
            409,
            "needs_clarification",
            "the Testing goal is not clear enough to design tests; answer or skip a clarification question first",
            {"confidence": report.score, "threshold": report.threshold},
        )
    parts = prompts.plan_parts(session, scope)
    _require_fits(parts)
    await _require_model()

    async def runner(job: jobs.Job) -> DoneData:
        result = await agent_loop.run(
            FEATURE,
            PlanDraft,
            parts,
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
        content = plan.build_content(draft, scope, session.current_goal)
        envelope = store.append_version(
            KIND,
            new_id("tp"),
            content,
            session_id=session.session_id,
            created_by="assistant",
            derived_from=_inspection_refs(inspections),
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


def _parse_if_match(if_match: str | None) -> int:
    """`If-Match: <version>` (quotes and W/ allowed): the version this edit was based on."""
    if if_match is None:
        raise ApiError(428, "if_match_required", "send If-Match: <version> from the plan version you edited")
    raw = if_match.strip().removeprefix("W/").strip('"')
    if not raw.isdigit():
        raise ApiError(400, "invalid_if_match", "If-Match must be the plan version, e.g. If-Match: 3")
    return int(raw)


@router.put("/plans/{tp_id}", response_model=TestPlanEditResult)
def edit_plan(tp_id: str, body: EditPlanRequest, if_match: str | None = Header(default=None)) -> TestPlanEditResult:
    """Whole-content replace: add/remove/reorder/reword are all this one operation.

    Every successful edit is a new version (vN+1), guarded by If-Match optimistic
    concurrency keyed on the version number. Identical content is a no-op (200,
    `changed: false`, nothing written).
    """
    expected_version = _parse_if_match(if_match)
    stored = _version(tp_id)
    if expected_version != stored.version:
        raise ApiError(
            409,
            "version_conflict",
            "the plan changed since this edit was based on it",
            {"latest_version": stored.version},
        )

    inspections = _plan_inspections(stored.content)
    content, problems = plan.apply_edit(body, tp_id, inspections, stored.content)
    if problems:
        raise ApiError(422, "invalid_plan", "the edited plan is invalid", {"problems": problems})

    new_hash = content_sha256(content.model_dump(mode="json"))
    if new_hash == stored.content_sha256:
        return TestPlanEditResult(**stored.model_dump(mode="json"), changed=False)

    try:
        envelope = store.append_version(
            KIND,
            tp_id,
            content,
            session_id=stored.session_id,
            created_by="tester",
            derived_from=[
                VersionRef(kind=KIND, id=tp_id, version=stored.version),
                *_inspection_refs(inspections),
            ],
            expected_version=expected_version,
        )
    except store.ConflictError as exc:
        raise ApiError(
            409,
            "version_conflict",
            "the plan changed since this edit was based on it",
            {"latest_version": exc.current_rev},
        ) from exc
    plan.remap_turns(tp_id, stored.content, content)

    return TestPlanEditResult(**_fields(envelope, store.list_versions(KIND, tp_id)), changed=True)


# ---------------------------------------------------------------- clarification (Story 5.3)
#
# One item clarified per /clarify call; code (plan.next_open_assumption, then 6.2's
# plan.next_unrenderable) picks it, never the client or the model. /clarification re-derives
# the same deterministic assumption target to key the stored turn by {tc_id, path}.
# Answering reuses apply_edit()/build_edit_case() (Story 5.2) -- it is not a separate, narrower
# rewrite of that logic.


@router.post("/plans/{tp_id}/clarify", response_model=PlanJob, status_code=202)
async def clarify(tp_id: str) -> PlanJob:
    """Ask about the next open (unskipped) assumption of this plan; when none is left, about the
    next unskipped check code can't turn into code (Story 6.2: code-built question, no model call)."""
    stored = _version(tp_id)
    turns = plan.load_turns(tp_id)
    target = plan.next_open_assumption(stored.content, turns)
    if target is None:
        missing = plan.next_unrenderable(stored.content, turns)
        if missing is None:
            raise ApiError(409, "no_open_assumptions", "nothing left to clarify")
        return _clarify_unrenderable(tp_id, stored, missing)
    scope = _clarify_scope(stored.session_id, stored.content)
    parts = prompts.plan_clarification_parts(target, stored.content, scope)
    _require_fits(parts)
    await _require_model()

    async def runner(job: jobs.Job) -> DoneData:
        result = await agent_loop.run(
            FEATURE,
            PlanClarificationOutput,
            parts,
            scope,
            session_id=stored.session_id,
            mode="plan_clarification",
            check=prompts.plan_clarification_check(target, scope),
            response_id=job.job_id,
            progress=job.progress,
        )
        response = result.response
        output = result.output if isinstance(result.output, PlanClarificationOutput) else None
        if output is None or not output.questions:
            raise jobs.JobError(
                "no_question",
                response.withheld_notice or "no clarification question passed validation",
                {"response_id": response.response_id},
            )
        return DoneData(result_kind="clarification", result_id=response.response_id, response_id=response.response_id)

    job = jobs.start(agent_loop.allocate_response_id(), stored.session_id, runner)
    return PlanJob(job_id=job.job_id)


def _clarify_unrenderable(tp_id: str, stored: TestPlanVersion, missing: plan.OpenAssumption) -> PlanJob:
    """Story 6.2: the question is built by code, so the job only stores the turn. The job id comes
    from allocate_response_id() like every test design job, but no response file is written under it."""
    case = next(c for c in stored.content.cases if c.tc_id == missing.tc_id)
    question = plan.unrenderable_question(case.tc_id, case.title, missing.item)

    async def runner(job: jobs.Job) -> DoneData:
        # /clarify stores this turn itself, so a repeated call (double click, retry) reuses the
        # item's open turn instead of storing a duplicate question
        open_turn = next(
            (
                t
                for t in reversed(plan.load_turns(tp_id))
                if (t.tc_id, t.path) == (missing.tc_id, missing.path) and t.answer is None and not t.skipped
            ),
            None,
        )
        turn = open_turn or plan.add_turn(tp_id, question, missing, reason="not_renderable")
        return DoneData(result_kind="clarification_turn", result_id=turn.clr_id)

    job = jobs.start(agent_loop.allocate_response_id(), stored.session_id, runner)
    return PlanJob(job_id=job.job_id)


@router.post("/plans/{tp_id}/clarification", response_model=PlanClarificationTurn)
def add_plan_clarification(tp_id: str, body: ClarifyResponseRequest) -> PlanClarificationTurn:
    """Store the question of a validated clarification response as a new turn, keyed by {tc_id, path}."""
    stored = _version(tp_id)
    path = agent_loop.response_path(stored.session_id, body.response_id)
    if not is_id(body.response_id, "resp") or not store.exists(path):
        raise ApiError(404, "response_not_found", f"response {body.response_id} is not stored in this session")
    response = AssistantResponse.model_validate(store.read_json(path))
    if response.mode != "plan_clarification" or not response.sections.next_step:
        raise ApiError(422, "no_question", "this response holds no validated clarification question")
    target = plan.next_open_assumption(stored.content, plan.load_turns(tp_id))
    if target is None:
        raise ApiError(409, "no_open_assumptions", "there are no open assumptions left to clarify")
    question = response.sections.next_step[0]
    return plan.add_turn(tp_id, question.text, target)


@router.post("/plans/{tp_id}/clarification/{clr_id}/answer", response_model=TestPlanEditResult)
def answer_plan_clarification(tp_id: str, clr_id: str, body: ClarificationAnswerRequest) -> TestPlanEditResult:
    """Apply the tester's answer through 5.2's validated edit path: basis becomes tester_confirmed
    (or observed, if holds_now() already proves it)."""
    text = body.text.strip()
    if not text:
        raise ApiError(422, "invalid_answer", "the answer must not be empty")
    stored = _version(tp_id)
    turn = plan.find_turn(tp_id, clr_id)
    if turn is None:
        raise ApiError(404, "clarification_not_found", f"no clarification turn {clr_id}")
    if turn.answer is not None or turn.skipped:
        raise ApiError(409, "clarification_closed", "this question was already answered or skipped")
    if plan.resolve_item(stored.content, turn.tc_id, turn.path) is None:
        raise ApiError(404, "item_not_found", f"{turn.tc_id} {turn.path} is no longer part of the latest version")

    inspections = _plan_inspections(stored.content)
    edit_body = plan.build_answer_edit(stored.content, turn.tc_id, turn.path, text, turn.reason)
    content, problems = plan.apply_edit(edit_body, tp_id, inspections, stored.content)
    if problems:
        raise ApiError(422, "invalid_plan", "the answer could not be applied", {"problems": problems})

    try:
        envelope = store.append_version(
            KIND,
            tp_id,
            content,
            session_id=stored.session_id,
            created_by="tester",
            derived_from=[
                VersionRef(kind=KIND, id=tp_id, version=stored.version),
                *_inspection_refs(inspections),
            ],
            expected_version=stored.version,
        )
    except store.ConflictError as exc:
        raise ApiError(
            409,
            "version_conflict",
            "the plan changed since this answer was computed",
            {"latest_version": exc.current_rev},
        ) from exc
    plan.close_turn(tp_id, clr_id, answer=text, skipped=False)
    return TestPlanEditResult(**_fields(envelope, store.list_versions(KIND, tp_id)), changed=True)


@router.post("/plans/{tp_id}/clarification/{clr_id}/skip", response_model=PlanClarificationTurn)
def skip_plan_clarification(tp_id: str, clr_id: str) -> PlanClarificationTurn:
    """Explicit skip only: the item's basis is untouched and it's excluded from future /clarify picks."""
    _version(tp_id)
    turn = plan.find_turn(tp_id, clr_id)
    if turn is None:
        raise ApiError(404, "clarification_not_found", f"no clarification turn {clr_id}")
    if turn.answer is not None or turn.skipped:
        raise ApiError(409, "clarification_closed", "this question was already answered or skipped")
    return plan.close_turn(tp_id, clr_id, answer=None, skipped=True)


@router.get("/plans/{tp_id}/clarification", response_model=list[PlanClarificationTurn])
def list_plan_clarification(tp_id: str) -> list[PlanClarificationTurn]:
    """Every stored clarification turn of this plan, oldest first."""
    _version(tp_id)
    return plan.load_turns(tp_id)


# ---------------------------------------------------------------- approval (Story 5.4)


@router.post("/plans/{tp_id}/approve", response_model=Approval)
def approve_plan(tp_id: str, body: ApprovePlanRequest) -> Approval:
    """Record a G1 Approval for the exact version the tester reviewed.

    Refused (409) if `version` is not the plan's current latest version, if
    `content_sha256` does not match that version's stored hash, or if any
    precondition/expected result is still basis `assumption`. Re-approving the
    same version is allowed: `gates.require` only needs one matching Approval.
    """
    stored = _version(tp_id)
    if body.version != stored.version:
        raise ApiError(
            409,
            "version_conflict",
            "only the plan's current latest version may be approved",
            {"latest_version": stored.version},
        )
    if body.content_sha256 != stored.content_sha256:
        raise ApiError(409, "content_mismatch", "content_sha256 does not match the stored version")
    open_items = plan.open_assumptions(stored.content)
    if open_items:
        raise ApiError(
            409,
            "assumptions_remain",
            "every precondition and expected result must be resolved before approval",
            {"open": [{"tc_id": item.tc_id, "path": item.path} for item in open_items]},
        )
    return gates.record(
        Gate.G1,
        stored.session_id,
        target=VersionRef(kind=KIND, id=tp_id, version=stored.version),
        content_sha256=stored.content_sha256,
    )


# ---------------------------------------------------------------- revision (Story 7.3)
#
# Nothing is revised without the tester's feedback, and nothing is applied without their accept.
# The run is evidence only: it is read through the store and never written here.

_FAULT_WARNING = "This failure looks like a fault in the application"


def _run_case(run_id: str, tc_id: str) -> tuple[RunResult, RunCase, TestCodeContent]:
    """One finished test of a run, and the code it ran."""
    if not is_id(run_id, "run") or not store.exists(f"runs/{run_id}/request.json"):
        raise ApiError(404, "run_not_found", f"run {run_id} is not stored")
    if not store.exists(f"runs/{run_id}/run.json"):
        raise ApiError(409, "run_not_finished", f"run {run_id} has not finished yet")
    result = RunResult.model_validate(store.read_json(f"runs/{run_id}/run.json"))
    case = next((c for c in result.cases if c.tc_id == tc_id), None)
    if case is None:
        raise ApiError(404, "case_not_found", f"run {run_id} has no result for {tc_id}")
    code = store.read_version("test_code", result.code_id, result.version)
    return result, case, TestCodeContent.model_validate(code.content)


def _case_of(content: TestPlanContent, tc_id: str):
    return next((c for c in content.cases if c.tc_id == tc_id), None)


@router.post("/plans/{tp_id}/revise", response_model=PlanJob, status_code=202)
async def revise_case(tp_id: str, body: ReviseRequest) -> PlanJob:
    """Ask the model for a revision of one case from the tester's feedback; stored as a proposal."""
    stored = _version(tp_id)
    _, result, code = _run_case(body.run_id, body.tc_id)
    if code.tp_id != tp_id:
        raise ApiError(409, "run_of_another_plan", f"run {body.run_id} did not run code of this plan")
    case = _case_of(stored.content, body.tc_id)
    if case is None:
        raise ApiError(409, "case_deleted", f"{body.tc_id} is no longer part of the plan")
    feedback = [
        f.text
        for f in map(RunFeedback.model_validate, store.read_jsonl(f"runs/{body.run_id}/feedback.jsonl"))
        if f.tc_id == body.tc_id
    ]
    if not feedback:
        raise ApiError(409, "no_feedback", "give feedback on this test before asking for a revision")
    scope = _clarify_scope(stored.session_id, stored.content)
    plan_moved = stored.version != code.plan_version
    parts = prompts.revision_parts(case, result, feedback, stored.content.goal, scope, plan_moved=plan_moved)
    _require_fits(parts)
    await _require_model()

    async def runner(job: jobs.Job) -> DoneData:
        loop = await agent_loop.run(
            FEATURE,
            RevisionDraft,
            parts,
            scope,
            session_id=stored.session_id,
            mode="plan_revision",
            check=revise.check_revision(case, scope),
            response_id=job.job_id,
            progress=job.progress,
        )
        response = loop.response
        draft = loop.output if isinstance(loop.output, RevisionDraft) else None
        if draft is None or not draft.cases:
            raise jobs.JobError(
                "no_proposal",
                "No revision was proposed: every draft removed or weakened a check or broke the plan's rules.",
                {"response_id": response.response_id, "errors": response.validation.errors},
            )
        proposed, changes, _ = revise.merge(case, plan.to_case(draft.cases[0], case.tc_id, scope))
        warning = None
        if draft.application_fault:
            reason = (draft.fault_reason or "").strip()[:300]
            warning = f"{_FAULT_WARNING}: {reason}" if reason else f"{_FAULT_WARNING}."
        revise.save_proposal(
            PlanProposal(
                tp_id=tp_id,
                tc_id=case.tc_id,
                run_id=body.run_id,
                response_id=response.response_id,
                base_version=stored.version,
                run_plan_version=code.plan_version,
                plan_moved=plan_moved,
                application_warning=warning,
                previous=case,
                case=proposed,
                changes=changes,
            )
        )
        return DoneData(result_kind="proposal", result_id=response.response_id, response_id=response.response_id)

    job = jobs.start(agent_loop.allocate_response_id(), stored.session_id, runner)
    return PlanJob(job_id=job.job_id)


@router.get("/plans/{tp_id}/proposals", response_model=list[PlanProposal])
def list_proposals(tp_id: str) -> list[PlanProposal]:
    """The open proposals of this plan, at most one per case."""
    _version(tp_id)
    return revise.load_proposals(tp_id)


def _proposal(tp_id: str, response_id: str) -> PlanProposal:
    found = next((p for p in revise.load_proposals(tp_id) if p.response_id == response_id), None)
    if found is None:
        raise ApiError(404, "proposal_not_found", f"no open proposal {response_id}")
    return found


@router.post("/plans/{tp_id}/proposals/{response_id}/accept", response_model=TestPlanEditResult)
def accept_proposal(tp_id: str, response_id: str, if_match: str | None = Header(default=None)) -> TestPlanEditResult:
    """Save the proposed case as a new plan version, which needs G1 again."""
    expected_version = _parse_if_match(if_match)
    stored = _version(tp_id)
    if expected_version != stored.version:
        raise ApiError(409, "version_conflict", "the plan changed", {"latest_version": stored.version})
    proposal = _proposal(tp_id, response_id)
    current = _case_of(stored.content, proposal.tc_id)
    if current is None:
        raise ApiError(409, "case_deleted", f"{proposal.tc_id} is no longer part of the plan")
    if current != proposal.previous:  # accepting would undo the newer edit
        raise ApiError(
            409, "proposal_outdated", f"{proposal.tc_id} changed since this proposal was made; revise it again"
        )

    inspections = _plan_inspections(stored.content)
    body = revise.build_accept_edit(stored.content, proposal.case)
    _, problems = plan.apply_edit(body, tp_id, inspections, stored.content)
    if problems:
        raise ApiError(422, "invalid_plan", "the proposal could not be applied", {"problems": problems})
    # Only the revised case is replaced, with the proposal's basis: apply_edit would call a changed
    # item observed when the page already shows it, and could relabel other cases.
    content = stored.content.model_copy(
        update={"cases": [proposal.case if c.tc_id == proposal.tc_id else c for c in stored.content.cases]}
    )

    if content_sha256(content.model_dump(mode="json")) == stored.content_sha256:
        revise.remove_proposal(tp_id, response_id)
        return TestPlanEditResult(**stored.model_dump(mode="json"), changed=False)
    try:
        envelope = store.append_version(
            KIND,
            tp_id,
            content,
            session_id=stored.session_id,
            created_by="tester",
            derived_from=[VersionRef(kind=KIND, id=tp_id, version=stored.version), *_inspection_refs(inspections)],
            expected_version=expected_version,
        )
    except store.ConflictError as exc:
        raise ApiError(409, "version_conflict", "the plan changed", {"latest_version": exc.current_rev}) from exc
    revise.remove_proposal(tp_id, response_id)
    return TestPlanEditResult(**_fields(envelope, store.list_versions(KIND, tp_id)), changed=True)


@router.post("/plans/{tp_id}/proposals/{response_id}/discard", response_model=PlanProposal)
def discard_proposal(tp_id: str, response_id: str) -> PlanProposal:
    """Drop an open proposal; the plan is not touched."""
    _version(tp_id)
    proposal = _proposal(tp_id, response_id)
    revise.remove_proposal(tp_id, response_id)
    return proposal
