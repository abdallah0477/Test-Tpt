"""Test maintenance (Story 8.2): compare a code version with new Inspections of its changed pages.

POST /rescans {code_id, version, pages: [{source_inspection_id, inspection_id}]} -> 201 repair
GET  /repairs/{rep_id}[?version=n]  -> one version of a repair (default: the latest)
GET  /repairs?code_id=              -> the code's repairs (one per code version), latest versions

The new Inspections are made the usual way (v1/inspection) before the call. No model is called, no
test code or plan changes, and stored Inspections are only read. v1/maintenance is the only writer
of artifacts/repair/ (store.append_version). Comparing a code version again appends to its repair.
"""

import threading

from contracts import (
    Inspection,
    InspectionStatus,
    RepairContent,
    TestCodeContent,
    VersionEnvelope,
    VersionRef,
    is_id,
    new_id,
)
from fastapi import APIRouter, Query

from app.utils import context, store
from app.utils.config import get_config
from app.utils.errors import ApiError
from app.v1.maintenance.compare import compare
from app.v1.maintenance.schemas import RepairVersion, RescanRequest

router = APIRouter(prefix="/api/v1/maintenance", tags=["maintenance"])

KIND = "repair"
CODE = "test_code"
CREATED_BY = "maintenance"
_rescan_lock = threading.Lock()  # two requests can't create two repairs for one code version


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


def _version(rep_id: str, version: int | None = None) -> RepairVersion:
    versions = store.list_versions(KIND, rep_id) if is_id(rep_id, "rep") else []
    if not versions:
        raise ApiError(404, "repair_not_found", f"repair {rep_id} is not stored")
    if version is not None and version not in versions:
        raise ApiError(404, "version_not_found", f"repair {rep_id} has no version {version}")
    envelope = store.read_version(KIND, rep_id, version)
    return RepairVersion(
        repair_id=envelope.id,
        version=envelope.version,
        versions=versions,
        session_id=envelope.session_id,
        created_at=envelope.created_at,
        created_by=envelope.created_by,
        derived_from=envelope.derived_from,
        content_sha256=envelope.content_sha256,
        content=RepairContent.model_validate(envelope.content),
    )


@router.post("/rescans", response_model=RepairVersion, status_code=201)
def rescan(body: RescanRequest) -> RepairVersion:
    """Compare one code version with new Inspections of its pages. Refusals (404/422) store nothing."""
    envelope = _code(body.code_id, body.version)
    content = TestCodeContent.model_validate(envelope.content)
    rescans = _rescans(envelope.session_id, content, body)
    sources = [context.session_inspection(envelope.session_id, i) for i in content.inspection_ids]
    matching = get_config().matching
    repair = compare(
        body.code_id,
        body.version,
        content,
        sources,
        rescans,
        margin=matching.margin,
        threshold=matching.threshold,
    )
    derived_from = [
        VersionRef(kind=CODE, id=body.code_id, version=body.version),
        *(
            VersionRef(kind="inspection", id=i, version=1)
            for i in dict.fromkeys(i.inspection_id for i in [*sources, *rescans])
        ),
    ]
    with _rescan_lock:
        rep_id = next((r for r, v in _repair_ids(body.code_id) if v == body.version), None) or new_id("rep")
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
