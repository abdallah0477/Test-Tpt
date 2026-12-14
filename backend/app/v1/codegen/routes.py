"""Code generation (Story 6.1): Page Object code from a G1-approved test plan version.

POST /code {tp_id, version} -> 201 new version | 200 unchanged (`changed: false`)
GET  /code/{code_id}[?version=n]  -> one version with rendered files and warnings
GET  /code?tp_id=                 -> the plan's code artifact (0 or 1), latest version
POST /code/{code_id}/validate {version}   -> a new static validation record (Story 6.3)
GET  /code/{code_id}/validation[?version=n] -> {version, static, live: latest record of each | null}
POST /code/{code_id}/verify {version, current_page_of?}
                                          -> 202 {job_id}; live locator check in the Runner (Story 6.4):
                                             every page by address, or one page on the current tab (6.8)
GET  /events/{job_id}                     -> SSE; job_done.data {result_kind "validation", result_id code_id}
PUT  /code/{code_id}/members/{member} {strategy, args} (If-Match: <version>) -> vN+1 with that locator (Story 6.5);
                                          409 `member_broken` for a member a repair left broken (Story 8.5)
POST /code/{code_id}/approve {version, content_sha256} -> G2 Approval of exactly that version

No model call: content is built by code (build.py) and rendered from templates
(utils/code_render). Each plan has one code artifact; a newer plan version appends to it.
v1/codegen writes artifacts/test_code/ (store.append_version, AD-4, AD-5); v1/maintenance may
append a repaired version (Story 8.5). v1/codegen is the only writer of each artifact's
validation.jsonl (store.append_jsonl, in validate.py and verify.py).
Every newly appended version is statically validated (validate.py) before POST /code responds.
"""

import threading

from contracts import (
    Approval,
    Gate,
    Inspection,
    SseEvent,
    TestCodeContent,
    TestPlanContent,
    ValidationRecord,
    VersionEnvelope,
    VersionRef,
    content_sha256,
    is_id,
    new_id,
)
from fastapi import APIRouter, Header, Query, Response

from app.utils import context, gates, jobs, run_state, store
from app.utils.code_render import render_code, unrenderable
from app.utils.errors import ApiError
from app.utils.events import event_response
from app.utils.versioning import parse_if_match, version_conflict
from app.v1.codegen import build, validate, verify
from app.v1.codegen.schemas import (
    ApproveCodeRequest,
    CodeFile,
    CodeValidation,
    CodeWarning,
    GenerateCodeRequest,
    SwapLocatorRequest,
    TestCodeVersion,
    ValidateCodeRequest,
    VerifyCodeRequest,
    VerifyJob,
)

router = APIRouter(prefix="/api/v1/codegen", tags=["codegen"])

KIND = "test_code"
PLAN = "test_plan"
CREATED_BY = "codegen"
# Held by every writer of a code version or G2 approval: two requests can't create two code_ids for one plan,
# and the latest version can't move between reading it and writing on top of it (or approving it).
_generate_lock = threading.Lock()


def _plan_envelope(tp_id: str, version: int):
    if not is_id(tp_id, "tp") or not store.list_versions(PLAN, tp_id):
        raise ApiError(404, "test_plan_not_found", f"test plan {tp_id} is not stored")
    if version not in store.list_versions(PLAN, tp_id):
        raise ApiError(404, "version_not_found", f"test plan {tp_id} has no version {version}")
    return store.read_version(PLAN, tp_id, version)


def _inspection(inspection_id: str) -> Inspection:
    path = context.inspection_path(inspection_id)
    if not is_id(inspection_id, "ins") or not store.exists(path):
        raise ApiError(404, "inspection_not_found", f"inspection {inspection_id} is not stored")
    return Inspection.model_validate(store.read_json(path))


def _inspections(content: TestCodeContent) -> list[Inspection]:
    """The stored Inspection of each page object, start page first, then any other Inspection a
    broken member cites (Story 8.5)."""
    return [_inspection(i) for i in content.cited_inspection_ids]


def _envelope(code_id: str, version: int | None = None) -> tuple[VersionEnvelope, list[int]]:
    """One stored version (latest when None) and every version number; 404 when either is unknown."""
    if not is_id(code_id, "code") or not store.list_versions(KIND, code_id):
        raise ApiError(404, "test_code_not_found", f"test code {code_id} is not stored")
    versions = store.list_versions(KIND, code_id)
    if version is not None and version not in versions:
        raise ApiError(404, "version_not_found", f"test code {code_id} has no version {version}")
    return store.read_version(KIND, code_id, version), versions


def _version(code_id: str, version: int | None = None, *, changed: bool = False) -> TestCodeVersion:
    envelope, versions = _envelope(code_id, version)
    content = TestCodeContent.model_validate(envelope.content)
    files = [CodeFile(path=path, text=text) for path, text in render_code(content).items()]
    warnings = [CodeWarning(**w) for w in build.warnings(content, *_inspections(content))]
    return TestCodeVersion(
        code_id=envelope.id,
        version=envelope.version,
        versions=versions,
        session_id=envelope.session_id,
        created_at=envelope.created_at,
        created_by=envelope.created_by,
        derived_from=envelope.derived_from,
        restored_from=envelope.restored_from,
        content_sha256=envelope.content_sha256,
        content=content,
        files=files,
        warnings=warnings,
        changed=changed,
        approved=_approved(envelope),
    )


def _approved(envelope: VersionEnvelope) -> bool:
    """A G2 approval for exactly this code_id, version and hash."""
    target = VersionRef(kind=KIND, id=envelope.id, version=envelope.version)
    return any(
        a.gate is Gate.G2 and a.target == target and a.content_sha256 == envelope.content_sha256
        for a in gates.approvals(envelope.session_id)
    )


def _code_id_for(tp_id: str) -> str | None:
    """The plan's code artifact, found by the latest version's content.tp_id."""
    for code_id in store.list_dir(f"artifacts/{KIND}"):
        if is_id(code_id, "code") and store.list_versions(KIND, code_id):
            if store.read_version(KIND, code_id).content.get("tp_id") == tp_id:
                return code_id
    return None


@router.post("/code", response_model=TestCodeVersion, status_code=201)
def generate_code(body: GenerateCodeRequest, response: Response) -> TestCodeVersion:
    """Generate code from a G1-approved plan version. Refusals (403/404/409/422) store nothing."""
    envelope = _plan_envelope(body.tp_id, body.version)
    gates.require("codegen.generate", envelope.session_id, body.tp_id, body.version)

    plan = TestPlanContent.model_validate(envelope.content)
    items = unrenderable(plan)
    if items:
        raise ApiError(
            409,
            "not_renderable",
            "some checks can't be turned into code without more detail; clarify them in the plan",
            {"items": items},
        )
    inspections = [_inspection(i) for i in plan.inspection_ids]
    derived_from = [
        VersionRef(kind=PLAN, id=body.tp_id, version=body.version),
        *(VersionRef(kind="inspection", id=i.inspection_id, version=1) for i in inspections),
    ]

    with _generate_lock:
        code_id = _code_id_for(body.tp_id)
        latest = None if code_id is None else store.read_version(KIND, code_id)
        previous = None if latest is None else TestCodeContent.model_validate(latest.content)
        first, *more = inspections
        content = build.build(body.tp_id, body.version, plan, first, previous, more=more)
        if latest is not None and latest.content_sha256 == content_sha256(content.model_dump(mode="json")):
            response.status_code = 200
            return _version(code_id, latest.version, changed=False)
        expected_version = None if latest is None else latest.version
        code_id = code_id or new_id("code")
        derived_from += [  # the new pages of a kept repair (Story 8.5)
            VersionRef(kind="inspection", id=i, version=1)
            for i in content.cited_inspection_ids
            if i not in plan.inspection_ids
        ]
        stored = store.append_version(
            KIND,
            code_id,
            content,
            session_id=envelope.session_id,
            created_by=CREATED_BY,
            derived_from=derived_from,
            expected_version=expected_version,
        )
    validate.validate(code_id, stored, *_inspections(content))  # a kept repair cites new Inspections
    return _version(code_id, stored.version, changed=True)


@router.get("/code/{code_id}", response_model=TestCodeVersion)
def get_code(code_id: str, version: int | None = Query(default=None, ge=1)) -> TestCodeVersion:
    """The latest version of a code artifact, or `?version=n`, with its rendered files."""
    return _version(code_id, version)


@router.get("/code", response_model=list[TestCodeVersion])
def list_code(tp_id: str = Query()) -> list[TestCodeVersion]:
    """The plan's code artifact at its latest version: a list of 0 or 1."""
    if not is_id(tp_id, "tp") or not store.list_versions(PLAN, tp_id):
        raise ApiError(404, "test_plan_not_found", f"test plan {tp_id} is not stored")
    code_id = _code_id_for(tp_id)
    return [] if code_id is None else [_version(code_id)]


@router.put("/code/{code_id}/members/{member}", response_model=TestCodeVersion)
def swap_locator(
    code_id: str, member: str, body: SwapLocatorRequest, if_match: str | None = Header(default=None)
) -> TestCodeVersion:
    """A new version in which one member uses another observed locator; cases are untouched (AD-17).

    The new version is neither validated nor approved. The locator already in use is a no-op
    (200, `changed: false`, nothing written).
    """
    expected_version = parse_if_match(if_match, "code", "reviewed")
    stale = "the code changed since this swap was based on it"
    with _generate_lock:
        envelope, _ = _envelope(code_id)
        if expected_version != envelope.version:
            raise version_conflict(stale, envelope.version)
        content = TestCodeContent.model_validate(envelope.content)
        found = next(
            ((po, i) for po in content.page_objects for i, m in enumerate(po.members) if m.name == member), None
        )
        if found is None:
            raise ApiError(404, "member_not_found", f"test code {code_id} has no member {member}")
        page, index = found
        members = page.members
        current = members[index]
        if current.broken:
            raise ApiError(
                409,
                "member_broken",
                f"{member} was not found on the changed page; edit the plan instead of its locator",
                {"member": member},
            )
        inspection = _inspection(current.finding.inspection_id)
        finding = next((f for f in inspection.findings if f.finding_id == current.finding.finding_id), None)
        wanted = (body.strategy.value, tuple(sorted(body.args.items())))
        candidate = next((c for c in (finding.locators if finding else []) if c.identity() == wanted), None)
        if candidate is None:
            raise ApiError(
                422,
                "not_a_candidate",
                f"that locator was not observed for {current.finding.finding_id}",
                {"member": member, "finding_id": current.finding.finding_id},
            )
        if candidate.identity() == (current.strategy.value, tuple(sorted(current.args.items()))):
            return _version(code_id, envelope.version, changed=False)
        members[index] = current.model_copy(
            update={"strategy": candidate.strategy, "args": dict(candidate.args), "swapped": True}
        )
        try:
            stored = store.append_version(
                KIND,
                code_id,
                content,
                session_id=envelope.session_id,
                created_by="tester",
                derived_from=[
                    VersionRef(kind=KIND, id=code_id, version=envelope.version),
                    VersionRef(kind=PLAN, id=content.tp_id, version=content.plan_version),
                    *(VersionRef(kind="inspection", id=i, version=1) for i in content.cited_inspection_ids),
                ],
                expected_version=expected_version,
            )
        except store.ConflictError as exc:
            raise version_conflict(stale, exc.current_rev) from exc
    return _version(code_id, stored.version, changed=True)


@router.post("/code/{code_id}/approve", response_model=Approval)
def approve_code(code_id: str, body: ApproveCodeRequest) -> Approval:
    """Record a G2 Approval for the exact version the tester reviewed.

    Refused (409) unless `version` is the latest, `content_sha256` is its stored hash, and the
    latest static and latest live records of that version both passed for that hash.
    Re-approving is allowed.
    """
    with _generate_lock:
        envelope, _ = _envelope(code_id)
        if body.version != envelope.version:
            raise version_conflict("only the code's current latest version may be approved", envelope.version)
        if body.content_sha256 != envelope.content_sha256:
            raise ApiError(409, "content_mismatch", "content_sha256 does not match the stored version")
        missing = []
        for kind in ("static", "live"):
            record = validate.latest_record(code_id, envelope.version, kind)
            if record is None or not record.passed or record.content_sha256 != envelope.content_sha256:
                missing.append(kind)
        if missing:
            raise ApiError(
                409,
                "not_validated",
                "this version needs a passing static and live check before approval",
                {"missing": missing},
            )
        return gates.record(
            Gate.G2,
            envelope.session_id,
            target=VersionRef(kind=KIND, id=code_id, version=envelope.version),
            content_sha256=envelope.content_sha256,
        )


@router.post("/code/{code_id}/validate", response_model=ValidationRecord)
def validate_code(code_id: str, body: ValidateCodeRequest) -> ValidationRecord:
    """Re-run static validation of one stored version; appends and returns a new record."""
    envelope, _ = _envelope(code_id, body.version)
    content = TestCodeContent.model_validate(envelope.content)
    return validate.validate(code_id, envelope, *_inspections(content))


@router.get("/code/{code_id}/validation", response_model=CodeValidation)
def get_validation(code_id: str, version: int | None = Query(default=None, ge=1)) -> CodeValidation:
    """The latest static and live records of `?version=n` (default: the latest version), or null."""
    envelope, _ = _envelope(code_id, version)
    return CodeValidation(
        version=envelope.version,
        static=validate.latest_record(code_id, envelope.version),
        live=validate.latest_record(code_id, envelope.version, kind="live"),
    )


@router.post("/code/{code_id}/verify", response_model=VerifyJob, status_code=202)
async def verify_code(code_id: str, body: VerifyCodeRequest) -> VerifyJob:
    """Check one stored version's locators on the live page; the outcome is a `live` validation record."""
    envelope, _ = _envelope(code_id, body.version)
    content = TestCodeContent.model_validate(envelope.content)
    if body.current_page_of is not None and body.current_page_of not in content.inspection_ids:
        raise ApiError(404, "page_not_in_code", f"this code has no page of Inspection {body.current_page_of}")
    run_state.require_idle()
    job = verify.start(code_id, envelope, content, body.current_page_of)
    return VerifyJob(job_id=job.job_id)


@router.get(
    "/events/{job_id}",
    response_model=SseEvent,
    responses={200: {"content": {"text/event-stream": {}}, "description": "SSE stream of contracts SseEvent"}},
)
async def verify_events(job_id: str):
    running = jobs.job(job_id) if is_id(job_id, "vfy") else None
    if running is None:
        raise ApiError(404, "job_not_found", f"unknown codegen job {job_id}")
    return event_response(jobs.events(running))
