"""Story 8.3: the model explains each flagged member of a repair; it never decides anything.

One agent_loop run per `changed` or `ambiguous` member (validate, retry, block). The model sees the
old element (page 1), the scored candidates (page 2) and their differences, and may cite only those
elements and quote only their exact values. Its explanations are stored beside the repair in
artifacts/repair/{rep}/explanations.json, keyed by "{page}.{member}", never as repair versions, so
nothing it writes can change a member, candidate, score or status, or what is approved.

A stored explanation is reused while the member's evidence (old element and scored candidates) is the
same; only an `unavailable` one is asked again. A blocked or unreachable model leaves the member with
its evidence and a plain note.
"""

import logging
import re

from contracts import (
    Inspection,
    MemberStatus,
    RepairContent,
    RepairExplanation,
    RepairMember,
    ValidationOutcome,
    content_sha256,
)
from contracts.models import Model
from pydantic import BaseModel, Field

from app.utils import agent_loop, model_client, store
from app.utils.agent_loop import Claim, LoopScope
from app.utils.context import inspection_path
from app.v1.maintenance import prompts

log = logging.getLogger("app.maintenance")

FEATURE = "maintenance"
FLAGGED = (MemberStatus.changed, MemberStatus.ambiguous)
NOTE_UNAVAILABLE = "No explanation: the model is unavailable. The evidence above is complete without it."
NOTE_ERROR = "No explanation: the model returned an error. The evidence above is complete without it."
NOTE_BLOCKED = "No explanation: none of the model's claims could be verified. The evidence above is complete."
_FINDING_ID = re.compile(r"\bf_\d{3,}\b")


class ExplanationOutput(Model):
    """Model-facing schema: claims only. Nothing in it can pick, order or score a candidate."""

    observed: list[Claim] = Field(default_factory=list, description="Facts in the data; each cites finding_ids")
    inferred: list[Claim] = Field(default_factory=list, description="At most two; what the differences mean")


# ---------------------------------------------------------------- stored explanations


def path(rep_id: str) -> str:
    return f"artifacts/repair/{rep_id}/explanations.json"


def key(member: RepairMember) -> str:
    return f"{member.page}.{member.name}"


def evidence_sha256(member: RepairMember) -> str:
    """What an explanation is about: the old element and the scored candidates (not the status, which
    a tester's answer may change while the evidence stays the same)."""
    return content_sha256(
        {
            "old_finding": member.old_finding.model_dump(mode="json"),
            "old_locator": member.old_locator.model_dump(mode="json"),
            "candidates": [c.model_dump(mode="json") for c in member.candidates],
        }
    )


def load(rep_id: str) -> dict[str, RepairExplanation]:
    if not store.exists(path(rep_id)):
        return {}
    data = store.read_json(path(rep_id)).get("explanations", {})
    return {k: RepairExplanation.model_validate(v) for k, v in data.items()}


def save(rep_id: str, name: str, explanation: RepairExplanation) -> None:
    def change(current: dict) -> dict:
        return {"explanations": {**current.get("explanations", {}), name: explanation.model_dump(mode="json")}}

    store.update_json(path(rep_id), change, expected_rev=None)


def flagged(content: RepairContent) -> list[RepairMember]:
    return [m for m in content.members if m.status in FLAGGED]


def current(rep_id: str, content: RepairContent) -> dict[str, RepairExplanation]:
    """The stored explanations that still fit the flagged members of `content`."""
    stored = load(rep_id)
    found = {}
    for member in flagged(content):
        explanation = stored.get(key(member))
        if explanation is not None and explanation.evidence_sha256 == evidence_sha256(member):
            found[key(member)] = explanation
    return found


def needed(rep_id: str, content: RepairContent, members: list[RepairMember]) -> list[RepairMember]:
    """The members to ask the model about: no fitting explanation yet, or the model was unavailable."""
    have = current(rep_id, content)
    return [m for m in members if key(m) not in have or have[key(m)].status == "unavailable"]


# ---------------------------------------------------------------- one member


def _inspection(inspection_id: str) -> Inspection:
    return Inspection.model_validate(store.read_json(inspection_path(inspection_id)))


def scope(content: RepairContent, member: RepairMember) -> LoopScope:
    """Page 1: the old element only; page 2: the shown candidates only (page-unique ids)."""
    page = next(p for p in content.pages if p.class_name == member.page)
    shown = [c.finding for c in member.candidates[: prompts.MAX_CANDIDATES]]
    new = LoopScope(_inspection(page.inspection_id), refs=shown, only=True)
    return LoopScope(_inspection(page.source_inspection_id), refs=[member.old_finding], only=True, more=[new])


def check(scope: LoopScope):
    """Every finding_id the text names must be one of the given elements."""
    allowed = set(scope.in_scope())

    def run(output: BaseModel) -> list[tuple[str | None, int | None, str]]:
        problems = []
        for name in agent_loop.claim_fields(output):
            for index, claim in enumerate(getattr(output, name)):
                for finding_id in dict.fromkeys(_FINDING_ID.findall(claim.text)):
                    if finding_id not in allowed:
                        problems.append((name, index, f"the text names {finding_id}, which is not a given element"))
        return problems

    return run


def _record(member: RepairMember, version: int, session_id: str, **fields) -> RepairExplanation:
    return RepairExplanation(
        member=member.name,
        page=member.page,
        repair_version=version,
        evidence_sha256=evidence_sha256(member),
        session_id=session_id,
        **fields,
    )


async def explain_member(
    content: RepairContent, version: int, member: RepairMember, *, session_id: str, progress=None
) -> RepairExplanation:
    """One grounded explanation; model failures become a note (raised only as ModelUnavailableError)."""
    member_scope = scope(content, member)
    try:
        loop = await agent_loop.run(
            FEATURE,
            ExplanationOutput,
            prompts.explain_parts(member, member_scope),
            member_scope,
            session_id=session_id,
            mode="repair_explanation",
            check=check(member_scope),
            progress=progress,
        )
    except model_client.ModelUnavailableError:
        raise
    except model_client.ModelError:
        log.warning("model error while explaining a repair member", extra={"session_id": session_id})
        return _record(member, version, session_id, status="unavailable", note=NOTE_ERROR)
    response = loop.response
    sections = response.sections
    has_claims = any(getattr(sections, name) for name in agent_loop.SECTIONS)
    blocked = response.validation.outcome is ValidationOutcome.blocked and not has_claims
    return _record(
        member,
        version,
        session_id,
        status="blocked" if blocked else "explained",
        response_id=response.response_id,
        call_ids=response.call_ids,
        sections=sections,
        withheld_notice=response.withheld_notice,
        note=NOTE_BLOCKED if blocked else None,
    )


def unavailable(member: RepairMember, version: int, session_id: str) -> RepairExplanation:
    return _record(member, version, session_id, status="unavailable", note=NOTE_UNAVAILABLE)
