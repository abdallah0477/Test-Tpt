"""Version history (Stories 9.1, 9.2): list an artifact's versions, diff two of them as text, restore one.

GET  /{kind}/{id}                      -> VersionList: every version with its approvals
GET  /{kind}/{id}/diff?from=a&to=b     -> VersionDiff: line diff from version a to version b
POST /{kind}/{id}/restore {version}    -> RestoreResult: a new latest version with that version's content

`kind` is test_plan or test_code. A plan diffs as pretty-printed canonical JSON (`plan.json`), code as
the files rendered from its `content` (diff.py). List and diff are read-only. Restore only appends a
version file (never edits or deletes one) and never records an approval, validates or runs; no model.
Unknown kind, id or version: 404 kind_not_found / artifact_not_found / version_not_found.
"""

from contracts import TestCodeContent, VersionEnvelope, VersionRef, is_id
from fastapi import APIRouter, Header, Query, Response

from app.utils import gates, store
from app.utils.errors import ApiError
from app.utils.versioning import parse_if_match, version_conflict
from app.v1.versions import diff
from app.v1.versions.schemas import (
    RestoreRequest,
    RestoreResult,
    VersionApproval,
    VersionDiff,
    VersionInfo,
    VersionList,
)

router = APIRouter(prefix="/api/v1/versions", tags=["versions"])

ID_PREFIX = {"test_plan": "tp", "test_code": "code"}


def _versions(kind: str, id: str) -> list[int]:
    if kind not in ID_PREFIX:
        raise ApiError(404, "kind_not_found", f"versions are kept for test_plan and test_code, not {kind}")
    versions = store.list_versions(kind, id) if is_id(id, ID_PREFIX[kind]) else []
    if not versions:
        raise ApiError(404, "artifact_not_found", f"{kind} {id} is not stored")
    return versions


def _read(kind: str, id: str, version: int, versions: list[int]) -> VersionEnvelope:
    if version not in versions:
        raise ApiError(404, "version_not_found", f"{kind} {id} has no version {version}", {"versions": versions})
    return store.read_version(kind, id, version)


def _info(envelope: VersionEnvelope) -> VersionInfo:
    target = VersionRef(kind=envelope.kind, id=envelope.id, version=envelope.version)
    return VersionInfo(
        version=envelope.version,
        created_at=envelope.created_at,
        created_by=envelope.created_by,
        derived_from=envelope.derived_from,
        restored_from=envelope.restored_from,
        content_sha256=envelope.content_sha256,
        approvals=[
            VersionApproval(gate=a.gate, approved_at=a.approved_at)
            for a in gates.approvals(envelope.session_id)
            if a.target == target and a.content_sha256 == envelope.content_sha256
        ],
    )


@router.get("/{kind}/{id}", response_model=VersionList)
def list_versions(kind: str, id: str) -> VersionList:
    """Every version of a test plan or test code, oldest first, with its approvals."""
    versions = _versions(kind, id)
    envelopes = [store.read_version(kind, id, v) for v in versions]
    return VersionList(
        kind=kind,
        id=id,
        session_id=envelopes[-1].session_id,
        versions=[_info(e) for e in envelopes],
    )


@router.get("/{kind}/{id}/diff", response_model=VersionDiff)
def diff_versions(
    kind: str,
    id: str,
    from_version: int = Query(alias="from"),
    to_version: int = Query(alias="to"),
) -> VersionDiff:
    """The line diff from version `from` to version `to`, per file. Equal content is `identical`."""
    versions = _versions(kind, id)
    old = _read(kind, id, from_version, versions)
    new = _read(kind, id, to_version, versions)
    identical = from_version == to_version or old.content_sha256 == new.content_sha256
    files = diff.diff_files(diff.files_of(kind, old.content), diff.files_of(kind, new.content))
    return VersionDiff(
        kind=kind,
        id=id,
        from_version=from_version,
        to_version=to_version,
        from_sha256=old.content_sha256,
        to_sha256=new.content_sha256,
        identical=identical,
        added=sum(f.added for f in files),
        removed=sum(f.removed for f in files),
        files=files,
    )


def _plan_versions(envelope: VersionEnvelope) -> tuple[int | None, int | None]:
    """For code: (the plan version it was made from, the plan's latest version). (None, None) for a plan."""
    if envelope.kind != "test_code":
        return None, None
    content = TestCodeContent.model_validate(envelope.content)
    plans = store.list_versions("test_plan", content.tp_id)
    return content.plan_version, plans[-1] if plans else None


def _restored(envelope: VersionEnvelope, changed: bool) -> RestoreResult:
    plan_version, latest_plan_version = _plan_versions(envelope)
    return RestoreResult(
        **_info(envelope).model_dump(),
        changed=changed,
        plan_version=plan_version,
        latest_plan_version=latest_plan_version,
    )


@router.post(
    "/{kind}/{id}/restore",
    response_model=RestoreResult,
    status_code=201,
    responses={200: {"model": RestoreResult, "description": "Same content as the latest: nothing written"}},
)
def restore_version(
    kind: str,
    id: str,
    body: RestoreRequest,
    response: Response,
    if_match: str | None = Header(default=None),
) -> RestoreResult:
    """Append a new latest version holding an earlier version's content, with `restored_from` set.

    `If-Match: <latest version>` is required (428 missing, 400 invalid, 409 `version_conflict` when stale).
    The new version has no approvals and, for code, no validation records, so every gate applies again.
    Content equal to the latest version's: 200 with that version, `changed: false`, nothing written.
    Restoring code never changes the plan, and restoring a plan never changes the code.
    """
    versions = _versions(kind, id)
    expected_version = parse_if_match(if_match, kind.removeprefix("test_"))
    stale = f"the {kind.removeprefix('test_')} changed since this restore was based on it"
    if expected_version != versions[-1]:
        raise version_conflict(stale, versions[-1])
    source = _read(kind, id, body.version, versions)
    latest = store.read_version(kind, id, versions[-1])
    if source.content_sha256 == latest.content_sha256:
        response.status_code = 200
        return _restored(latest, changed=False)
    derived_from = [
        VersionRef(kind=kind, id=id, version=source.version),
        *(ref for ref in source.derived_from if ref.kind != kind),
    ]
    try:
        stored = store.append_version(
            kind,
            id,
            source.content,
            session_id=latest.session_id,
            created_by="tester",
            derived_from=derived_from,
            restored_from=source.version,
            expected_version=expected_version,
        )
    except store.ConflictError as exc:
        raise version_conflict(stale, exc.current_rev) from exc
    return _restored(stored, changed=True)
