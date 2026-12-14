"""Request and response models of v1/versions (nothing here is stored as such)."""

from enum import StrEnum
from typing import Literal

from contracts import Gate, VersionRef
from contracts.models import Model, UtcDatetime
from pydantic import Field

VersionKind = Literal["test_plan", "test_code"]


class VersionApproval(Model):
    gate: Gate
    approved_at: UtcDatetime


class VersionInfo(Model):
    """One stored version, without its content."""

    version: int
    created_at: UtcDatetime
    created_by: str = Field(description="Who wrote it, e.g. tester, codegen or maintenance")
    derived_from: list[VersionRef]
    restored_from: int | None
    content_sha256: str
    approvals: list[VersionApproval] = Field(
        description="Approvals of exactly this version and its content_sha256, oldest first"
    )


class VersionList(Model):
    kind: VersionKind
    id: str
    session_id: str
    versions: list[VersionInfo] = Field(description="Every stored version, oldest first")


class RestoreRequest(Model):
    """Body of POST /{kind}/{id}/restore: the earlier version whose content becomes the new latest."""

    version: int = Field(ge=1)


class RestoreResult(VersionInfo):
    """The new latest version (or, when nothing changed, the unchanged latest one)."""

    changed: bool = Field(description="False when the content equals the latest version's; nothing was written")
    plan_version: int | None = Field(
        default=None, description="For test_code: the plan version this code was made from; null for a plan"
    )
    latest_plan_version: int | None = Field(
        default=None, description="For test_code: the plan's latest version now; null for a plan"
    )


class LineOp(StrEnum):
    same = "same"
    added = "added"
    removed = "removed"


class DiffLine(Model):
    op: LineOp
    text: str
    old_line: int | None = Field(default=None, description="1-based line in the `from` file; null when added")
    new_line: int | None = Field(default=None, description="1-based line in the `to` file; null when removed")


class FileDiff(Model):
    """Every line of both sides of one file, in order; a file only one version has is all added or removed."""

    path: str
    status: Literal["same", "modified", "added", "removed"]
    added: int
    removed: int
    lines: list[DiffLine]


class VersionDiff(Model):
    """The line diff `from` -> `to` (either may be the newer one)."""

    kind: VersionKind
    id: str
    from_version: int
    to_version: int
    from_sha256: str
    to_sha256: str
    identical: bool = Field(description="True when both versions have the same content")
    added: int
    removed: int
    files: list[FileDiff]
