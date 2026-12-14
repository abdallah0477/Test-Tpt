"""Request/response models of v1/maintenance (never stored as such; the stored shape is RepairContent)."""

from typing import Literal

from contracts import FindingRef, MemberStatus, RepairApplied, RepairContent, RepairExplanation, VersionRef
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


class UnrepairedMember(Model):
    """A member that still points at nothing in this version, with the cases it leaves affected."""

    member: str = Field(description="'{page}.{member}'")
    status: MemberStatus
    answer: Literal["none", "skip"] | None = Field(default=None, description="null when unanswered")
    affected: list[str] = Field(description="tc_id of every case still affected by it")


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
    explanations: dict[str, RepairExplanation] = Field(
        default_factory=dict,
        description="The model's explanations of flagged members, keyed by '{page}.{member}' (Story 8.3); "
        "stored beside the repair, never part of a version",
    )
    unrepaired: list[UnrepairedMember] = Field(
        default_factory=list,
        description="Members left unrepaired once the tester's answers count (Story 8.4), in member order",
    )
    applied: RepairApplied | None = Field(
        default=None,
        description="Set once a version of this repair was approved (G5) and applied (Story 8.5); "
        "the repair then takes no more answers",
    )


class ExplainRequest(Model):
    """Body of POST /repairs/{rep_id}/explain: one member ("name" or "Page.name"), or every flagged one."""

    member: str | None = None


class ExplainJob(Model):
    job_id: str


class AnswerRequest(Model):
    """Body of POST /repairs/{rep_id}/answers: one member ("name" or "Page.name") and the tester's answer."""

    member: str
    choice: FindingRef | Literal["none", "skip"]


class ApproveRepairRequest(Model):
    """Body of POST /repairs/{rep_id}/approve: the exact repair version the tester reviewed (Story 8.5)."""

    version: int = Field(ge=1)
    content_sha256: str
