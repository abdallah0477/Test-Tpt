"""Request/response models of v1/maintenance (never stored as such; the stored shape is RepairContent)."""

from contracts import RepairContent, VersionRef
from contracts.models import Model, UtcDatetime
from pydantic import Field


class RescanPage(Model):
    source_inspection_id: str = Field(description="An Inspection the code was built from")
    inspection_id: str = Field(description="The new Inspection of that page")


class RescanRequest(Model):
    """Body of POST /rescans: the code version and a new Inspection for every one of its pages."""

    code_id: str
    version: int = Field(ge=1)
    pages: list[RescanPage]


class RepairVersion(Model):
    """One stored version of a repair."""

    repair_id: str
    version: int
    versions: list[int] = Field(description="Every stored version number of this repair, oldest first")
    session_id: str
    created_at: UtcDatetime
    created_by: str
    derived_from: list[VersionRef]
    content_sha256: str
    content: RepairContent
