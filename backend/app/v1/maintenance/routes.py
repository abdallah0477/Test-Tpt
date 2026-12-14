"""Test maintenance (Story 8.2): compare a code version with new Inspections of its changed pages.

POST /rescans {code_id, version, pages: [{source_inspection_id, inspection_id}]} -> 201 repair
GET  /repairs/{rep_id}[?version=n]  -> one version of a repair (default: the latest)
GET  /repairs?code_id=              -> the code's repairs (one per code version), latest versions
POST /repairs/{rep_id}/answers {member, choice} (If-Match: <latest version>)
     -> 201 a new version with the tester's answer | 200 the same answer again (nothing stored)
POST /repairs/{rep_id}/explain {member?} -> 202 {job_id} -> SSE /events/{job_id}
     -> job_progress per model step and one "explained" step per member -> job_done
     {result_kind "repair_explanations", result_id rep_id, result_version}

Explanations (Story 8.3) are written by the model for the latest version's `changed` and
`ambiguous` members only, stored beside the repair (explain.py) and returned in `explanations` of a
repair version. They never change a repair version. A model that is down or blocked leaves a plain
note; the job still finishes.

Answers (Story 8.4): an `ambiguous` member is a question. The tester picks one of its candidates
that has a unique locator, "none" (the old element is not there) or "skip"; a `changed` member can
be answered "none" (not the same element) or with its matched candidate; `unchanged` and `missing`
members take no answer. An answer is stored in a new repair version beside the member's status,
candidates and scores, which never change; nothing is preselected and no model is asked. Every
repair version lists, per member still unrepaired, the cases still affected (`unrepaired`). The old
element and each candidate are FindingRefs, so their crops are
/api/v1/inspection/{inspection_id}/crops/{finding_id}.

Approve and apply (Story 8.5):
POST /repairs/{rep_id}/approve {version, content_sha256}
     -> 201 RepairApplied: G5 on exactly that repair version, then a new test_code version in which
        only where the page objects point changed (apply.py), with G2 on it | 200 the same
        RepairApplied when that version was applied already (nothing new)
     Refusals record and write nothing: 409 `content_mismatch` (not the latest repair version or not
     its hash), `code_changed` (the code moved past the compared version), `nothing_to_apply`,
     `repair_applied` (another version of it was applied). The new code version has no validation
     and no G3: it is checked, verified and approved for running the usual way (v1/codegen,
     v1/execution). Cases flagged for an old address or a broken member are listed as needing a
     plan edit, never edited. Once applied, a repair takes no more answers or rescans.

The new Inspections are made the usual way (v1/inspection) before the call. No model is called, no
plan changes, and stored Inspections are only read; only approving a repair appends test code.
v1/maintenance is the only writer of artifacts/repair/ (store.append_version, plus explanations.json
and applied.json beside the versions). Comparing a code version again appends to its repair.
"""

import threading

from contracts import (
    DoneData,
    FindingRef,
    Gate,
    Inspection,
    InspectionStatus,
    RepairAnswer,
    RepairApplied,
    RepairContent,
    RepairLocator,
    RepairMember,
    SseEvent,
    TestCodeContent,
    VersionEnvelope,
    VersionRef,
    is_id,
    new_id,
)
from contracts.models import answer_problem
from fastapi import APIRouter, Header, Query, Response

from app.utils import agent_loop, context, gates, jobs, model_client, store
from app.utils.config import get_config
from app.utils.errors import ApiError
from app.utils.events import event_response
from app.utils.versioning import parse_if_match, version_conflict
from app.v1.maintenance import apply, explain
from app.v1.maintenance.compare import compare, unrepaired
from app.v1.maintenance.schemas import (
    AnswerRequest,
    ApproveRepairRequest,
    ExplainJob,
    ExplainRequest,
    RepairVersion,
    RescanRequest,
    UnrepairedMember,
)

router = APIRouter(prefix="/api/v1/maintenance", tags=["maintenance"])

KIND = "repair"
CODE = "test_code"
CREATED_BY = "maintenance"
_repair_lock = threading.Lock()  # one writer of repairs at a time: no two repairs for one code version
_SSE = {200: {"description": "SSE stream of SseEvent", "content": {"text/event-stream": {}}}}


def _code(code_id: str, version: int | None = None) -> VersionEnvelope:
    """One stored code version (latest when None); 404 when unknown."""
    if not is_id(code_id, "code") or not store.list_versions(CODE, code_id):
        raise ApiError(404, "test_code_not_found", f"test code {code_id} is not stored")
    if version is not None and version not in store.list_versions(CODE, code_id):
        raise ApiError(404, "version_not_found", f"test code {code_id} has no version {version}")
    return store.read_version(CODE, code_id, version)


def _rescans(session_id: str, content: TestCodeContent, body: RescanRequest) -> list[Inspection]:
    """The new Inspection of each page object, in the page objects' order (422 otherwise)."""
    given = {p.source_inspection_id: p.inspection_id for p in body.pages}
    wanted = content.inspection_ids
    if len(body.pages) != len(given) or set(given) != set(wanted):
        raise ApiError(
            422,
            "pages_mismatch",
            "give one new Inspection for every page of the code",
            {"source_inspection_ids": wanted},
        )

    def bad(inspection_id: str, message: str) -> ApiError:
        return ApiError(422, "bad_rescan", message, {"inspection_id": inspection_id})

    if len(set(given.values())) != len(given):
        repeated = next(i for i in given.values() if list(given.values()).count(i) > 1)
        raise bad(repeated, f"inspection {repeated} is given for more than one page")
    found = []
    for source_id in wanted:
        inspection_id = given[source_id]
        try:
            inspection = context.session_inspection(session_id, inspection_id)
        except ApiError as exc:
            raise bad(inspection_id, exc.message) from exc
        if inspection.status is not InspectionStatus.complete:
            raise bad(inspection_id, f"inspection {inspection_id} is {inspection.status}, not complete")
        found.append(inspection)
    return found


def _repair_ids(code_id: str) -> list[tuple[str, int]]:
    """(rep_id, code_version) of every repair of the code, oldest first."""
    found = []
    for rep_id in store.list_dir(f"artifacts/{KIND}"):
        if is_id(rep_id, "rep") and store.list_versions(KIND, rep_id):
            content = store.read_version(KIND, rep_id).content
            if content.get("code_id") == code_id:
                found.append((rep_id, content.get("code_version")))
    return found


def _applied_path(rep_id: str) -> str:
    return f"artifacts/{KIND}/{rep_id}/applied.json"


def _applied(rep_id: str) -> RepairApplied | None:
    """The applied record of a repair (Story 8.5), or None while no version of it was applied."""
    path = _applied_path(rep_id)
    return RepairApplied.model_validate(store.read_json(path)) if store.exists(path) else None


def _refuse_applied(rep_id: str, applied: RepairApplied | None) -> None:
    if applied is not None:
        raise ApiError(
            409,
            "repair_applied",
            f"repair {rep_id} version {applied.repair_version} was applied already; rescan the new code version",
            {"repair_version": applied.repair_version, "code": applied.code.model_dump(mode="json")},
        )


def _version(rep_id: str, version: int | None = None) -> RepairVersion:
    versions = store.list_versions(KIND, rep_id) if is_id(rep_id, "rep") else []
    if not versions:
        raise ApiError(404, "repair_not_found", f"repair {rep_id} is not stored")
    if version is not None and version not in versions:
        raise ApiError(404, "version_not_found", f"repair {rep_id} has no version {version}")
    envelope = store.read_version(KIND, rep_id, version)
    content = RepairContent.model_validate(envelope.content)
    return RepairVersion(
        repair_id=envelope.id,
        version=envelope.version,
        versions=versions,
        session_id=envelope.session_id,
        created_at=envelope.created_at,
        created_by=envelope.created_by,
        derived_from=envelope.derived_from,
        content_sha256=envelope.content_sha256,
        content=content,
        explanations=explain.current(rep_id, content),
        unrepaired=[
            UnrepairedMember(
                member=explain.key(m),
                status=m.status,
                answer=m.answer.choice if m.answer else None,
                affected=m.affected,
            )
            for m in unrepaired(content)
        ],
        applied=_applied(rep_id),
    )


@router.post("/rescans", response_model=RepairVersion, status_code=201)
def rescan(body: RescanRequest) -> RepairVersion:
    """Compare one code version with new Inspections of its pages. Refusals (404/422) store nothing."""
    envelope = _code(body.code_id, body.version)
    content = TestCodeContent.model_validate(envelope.content)
    rescans = _rescans(envelope.session_id, content, body)
    sources = [context.session_inspection(envelope.session_id, i) for i in content.inspection_ids]
    cited = [  # Inspections only broken members of a repaired version cite (Story 8.5)
        context.session_inspection(envelope.session_id, i)
        for i in content.cited_inspection_ids
        if i not in content.inspection_ids
    ]
    matching = get_config().matching
    repair = compare(
        body.code_id,
        body.version,
        content,
        sources,
        rescans,
        margin=matching.margin,
        threshold=matching.threshold,
        cited=cited,
    )
    derived_from = [
        VersionRef(kind=CODE, id=body.code_id, version=body.version),
        *(
            VersionRef(kind="inspection", id=i, version=1)
            for i in dict.fromkeys(i.inspection_id for i in [*sources, *rescans])
        ),
    ]
    with _repair_lock:
        rep_id = next((r for r, v in _repair_ids(body.code_id) if v == body.version), None) or new_id("rep")
        _refuse_applied(rep_id, _applied(rep_id))
        stored = store.append_version(
            KIND,
            rep_id,
            repair,
            session_id=envelope.session_id,
            created_by=CREATED_BY,
            derived_from=derived_from,
        )
    return _version(rep_id, stored.version)


@router.get("/repairs/{rep_id}", response_model=RepairVersion)
def get_repair(rep_id: str, version: int | None = Query(default=None, ge=1)) -> RepairVersion:
    return _version(rep_id, version)


@router.get("/repairs", response_model=list[RepairVersion])
def list_repairs(code_id: str = Query()) -> list[RepairVersion]:
    _code(code_id)
    return [_version(rep_id) for rep_id, _ in _repair_ids(code_id)]


def _member(content: RepairContent, wanted: str) -> RepairMember:
    """The one member named "name" or "Page.name"; 404 when none, 422 when the name is on several pages."""
    found = [m for m in content.members if wanted in (m.name, explain.key(m))]
    if not found:
        raise ApiError(404, "member_not_found", f"the repair has no member {wanted}")
    if len(found) > 1:
        raise ApiError(
            422,
            "member_name_ambiguous",
            f"several pages have a member {wanted}; name it as Page.member",
            {"members": [explain.key(m) for m in found]},
        )
    return found[0]


# ---------------------------------------------------------------- answers (Story 8.4)


@router.post("/repairs/{rep_id}/answers", response_model=RepairVersion, status_code=201)
def answer(
    rep_id: str, body: AnswerRequest, response: Response, if_match: str | None = Header(default=None)
) -> RepairVersion:
    """Save the tester's answer for one member as a new version of the repair, based on the latest one.

    Refusals store nothing: 428/400 without a usable If-Match, 409 `version_conflict` when it is not
    the latest version, 404 `member_not_found`, 422 `bad_choice`. The same answer again is 200 with
    the latest version and nothing stored.
    """
    expected_version = parse_if_match(if_match, "repair", "answered")
    stale = "the repair changed since this answer was based on it"
    with _repair_lock:
        latest = _version(rep_id)
        _refuse_applied(rep_id, latest.applied)
        if expected_version != latest.version:
            raise version_conflict(stale, latest.version)
        content = latest.content.model_copy(deep=True)
        member = _member(content, body.member)
        problem = answer_problem(member, body.choice)
        if problem:
            raise ApiError(422, "bad_choice", problem, {"member": explain.key(member)})
        locator = None
        if isinstance(body.choice, FindingRef):
            chosen = next(c for c in member.candidates if c.finding == body.choice).locator
            locator = RepairLocator(strategy=chosen.strategy, args=dict(chosen.args))
        given = RepairAnswer(choice=body.choice, locator=locator)
        if member.answer == given:
            response.status_code = 200
            return latest
        index = content.members.index(member)
        content.members[index] = RepairMember.model_validate(
            {**member.model_dump(mode="json"), "answer": given.model_dump(mode="json")}
        )
        try:
            stored = store.append_version(
                KIND,
                rep_id,
                content,
                session_id=latest.session_id,
                created_by="tester",
                derived_from=[
                    VersionRef(kind=KIND, id=rep_id, version=latest.version),
                    *(ref for ref in latest.derived_from if ref.kind != KIND),
                ],
                expected_version=expected_version,
            )
        except store.ConflictError as exc:
            raise version_conflict(stale, exc.current_rev) from exc
    return _version(rep_id, stored.version)


# ---------------------------------------------------------------- approve and apply (Story 8.5)


@router.post("/repairs/{rep_id}/approve", response_model=RepairApplied, status_code=201)
def approve_repair(rep_id: str, body: ApproveRepairRequest, response: Response) -> RepairApplied:
    """Approve (G5) exactly the repair version the tester reviewed and apply it to the code version it
    compared. Every refusal records and writes nothing."""
    with _repair_lock:
        latest = _version(rep_id)
        if body.version not in latest.versions:
            raise ApiError(404, "version_not_found", f"repair {rep_id} has no version {body.version}")
        applied = latest.applied
        if applied is not None:
            if (applied.repair_version, applied.repair_sha256) == (body.version, body.content_sha256):
                response.status_code = 200
                return applied
            _refuse_applied(rep_id, applied)
        if (body.version, body.content_sha256) != (latest.version, latest.content_sha256):
            raise ApiError(
                409,
                "content_mismatch",
                "only the repair's latest version, with its stored content_sha256, can be approved",
                {"latest_version": latest.version, "content_sha256": latest.content_sha256},
            )
        repair = latest.content
        code = _code(repair.code_id)
        if code.version != repair.code_version:
            raise ApiError(
                409,
                "code_changed",
                f"test code {repair.code_id} has moved to version {code.version} since this comparison; "
                "rescan that version",
                {"code_version": repair.code_version, "latest_code_version": code.version},
            )
        before = TestCodeContent.model_validate(code.content)
        after = apply.apply(before, repair)  # 409 nothing_to_apply
        target = VersionRef(kind=KIND, id=rep_id, version=latest.version)
        gates.record(Gate.G5, latest.session_id, target=target, content_sha256=latest.content_sha256)
        gates.require("maintenance.apply", latest.session_id, rep_id, latest.version)
        try:
            stored = store.append_version(
                CODE,
                repair.code_id,
                after,
                session_id=code.session_id,
                created_by=CREATED_BY,
                derived_from=[
                    VersionRef(kind=CODE, id=repair.code_id, version=code.version),
                    target,
                    VersionRef(kind="test_plan", id=after.tp_id, version=after.plan_version),
                    *(VersionRef(kind="inspection", id=i, version=1) for i in after.cited_inspection_ids),
                ],
                expected_version=code.version,
            )
        except store.ConflictError as exc:
            raise ApiError(
                409,
                "code_changed",
                f"test code {repair.code_id} moved while the repair was applied; rescan the latest version",
                {"code_version": repair.code_version, "latest_code_version": exc.current_rev},
            ) from exc
        new_code = VersionRef(kind=CODE, id=repair.code_id, version=stored.version)
        # the repair diff was the review of the new version (G2); validation and G3 stay to do
        gates.record(Gate.G2, stored.session_id, target=new_code, content_sha256=stored.content_sha256)
        record = RepairApplied(
            repair_id=rep_id,
            repair_version=latest.version,
            repair_sha256=latest.content_sha256,
            code=new_code,
            code_sha256=stored.content_sha256,
            needs_plan_edit=apply.needs_plan_edit(before, repair),
        )
        store.write_once(_applied_path(rep_id), record)
    return record


# ---------------------------------------------------------------- explanations (Story 8.3)

_explaining: dict[str, tuple[str, set[str]]] = {}  # rep_id -> (job_id, member keys) of its last explain job


def _members(content: RepairContent, wanted: str | None):
    """The flagged members to explain: all of them, or the one named ("name" or "Page.name")."""
    if wanted is None:
        return explain.flagged(content)
    found = [_member(content, wanted)]
    if found[0].status not in explain.FLAGGED:
        raise ApiError(
            422,
            "member_not_flagged",
            f"{wanted} is {found[0].status.value}; only changed and ambiguous members are explained",
        )
    return found


@router.post("/repairs/{rep_id}/explain", response_model=ExplainJob, status_code=202)
async def explain_repair(rep_id: str, body: ExplainRequest | None = None) -> ExplainJob:
    """Explain the latest version's flagged members, one model run each. Stored explanations of the same
    evidence are reused without a call; a running job of this repair that covers the same members is
    returned instead of a second one."""
    stored = _version(rep_id)
    members = _members(stored.content, body.member if body else None)
    keys = {explain.key(m) for m in members}
    job_id, covered = _explaining.get(rep_id, ("", set()))
    running = jobs.job(job_id)
    if running is not None and not running.finished and keys <= covered:
        return ExplainJob(job_id=running.job_id)

    async def runner(job: jobs.Job) -> DoneData:
        todo = explain.needed(rep_id, stored.content, members)
        down = False
        for done, member in enumerate(todo, start=1):
            name = explain.key(member)

            def progress(step: str, message: str, n: int | None, total: int | None, name: str = name) -> None:
                job.progress(step, f"{name}: {message}", n, total)

            if down:
                record = explain.unavailable(member, stored.version, stored.session_id)
            else:
                try:
                    record = await explain.explain_member(
                        stored.content, stored.version, member, session_id=stored.session_id, progress=progress
                    )
                except model_client.ModelUnavailableError:
                    down = True  # no further calls in this job; every later member gets the same note
                    record = explain.unavailable(member, stored.version, stored.session_id)
            explain.save(rep_id, name, record)
            job.progress("explained", name, done, len(todo))
        return DoneData(result_kind="repair_explanations", result_id=rep_id, result_version=stored.version)

    job = jobs.start(agent_loop.allocate_response_id(), stored.session_id, runner)
    _explaining[rep_id] = (job.job_id, keys)
    return ExplainJob(job_id=job.job_id)


@router.get("/events/{job_id}", response_model=SseEvent, responses=_SSE)
async def explain_events(job_id: str):
    running = jobs.job(job_id) if is_id(job_id, "resp") else None
    if running is None:
        raise ApiError(404, "job_not_found", f"job {job_id} is not known")
    return event_response(jobs.events(running))
