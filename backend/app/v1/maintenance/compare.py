"""A code version + the Inspections it was built from + new ones -> RepairContent (Story 8.2).

Pure code, no model call, nothing stored. A member is compared only with the new Inspection of its
own page. Its status, in this order:

    missing    no element of the new page is of the same kind
    ambiguous  the best score is below the threshold, the top two are within the margin,
               another member claims the same element, or the element has no unique locator
    unchanged  the member's own locator is a unique candidate of the best match
    changed    otherwise; the best match's best unique locator is chosen

A member claims its best match when that score reaches the threshold and leads by more than the
margin.

The tester's answers (Story 8.4) never change a status; `unrepaired()` says which members still
point at nothing once they count.
"""

from collections import Counter
from collections.abc import Sequence
from urllib.parse import urldefrag

from contracts import (
    CheckKind,
    Finding,
    FindingRef,
    Inspection,
    Member,
    MemberStatus,
    RepairCandidate,
    RepairChoice,
    RepairContent,
    RepairFlag,
    RepairLocator,
    RepairMember,
    RepairPage,
    StepAction,
    TestCodeContent,
)

from app.utils.locator_choice import unique_locator
from app.v1.maintenance import matching

_EPSILON = 1e-9  # scores are rounded to 4 decimals; this only absorbs float subtraction noise


def _ref(inspection: Inspection, finding: Finding) -> FindingRef:
    return FindingRef(inspection_id=inspection.inspection_id, finding_id=finding.finding_id)


def _candidates(old: Finding, new: Inspection) -> list[tuple[Finding, RepairCandidate]]:
    """Every element of the same kind, highest score first (equal scores keep page order)."""
    scored = [
        (
            f,
            RepairCandidate(
                finding=_ref(new, f),
                score=matching.score(old.fingerprint, f.fingerprint),
                differences=matching.differences(old.fingerprint, f.fingerprint),
                locator=unique_locator(f),
            ),
        )
        for f in new.findings
        if matching.same_kind(old, f)
    ]
    return sorted(scored, key=lambda pair: -pair[1].score)


def _claim(candidates: list[RepairCandidate], margin: float, threshold: float) -> RepairCandidate | None:
    """The one clear best match, else None."""
    if not candidates or candidates[0].score < threshold:
        return None
    if len(candidates) > 1 and candidates[0].score - candidates[1].score <= margin + _EPSILON:
        return None
    return candidates[0]


def _affected(content: TestCodeContent, member: str) -> list[str]:
    return [
        case.tc_id
        for case in content.cases
        if any(item.member == member for item in [*case.preconditions, *case.steps, *case.expected])
    ]


def _choose(member: Member, finding: Finding, claim: RepairCandidate) -> tuple[MemberStatus, RepairChoice | None]:
    if claim.locator is None:
        return MemberStatus.ambiguous, None
    identity = (member.strategy.value, tuple(sorted(member.args.items())))
    kept = any(c.identity() == identity and c.match_count == 1 for c in finding.locators)
    status, locator = (MemberStatus.unchanged, member) if kept else (MemberStatus.changed, claim.locator)
    chosen = RepairLocator(strategy=locator.strategy, args=dict(locator.args))
    return status, RepairChoice(finding=claim.finding, locator=chosen)


def _address(url: str) -> str:
    return urldefrag(url).url.rstrip("/")


def _flags(content: TestCodeContent, pages: list[RepairPage]) -> list[RepairFlag]:
    """goto: the value is a moved page's old address. url_contains: the value is in a moved page's
    old address and not in its new one, so the check can no longer hold there."""
    moved = [p for p in pages if _address(p.old_url) != _address(p.new_url)]
    flags: list[RepairFlag] = []

    def flag(tc_id: str, kind: str, value: str, page: RepairPage) -> None:
        found = RepairFlag(tc_id=tc_id, kind=kind, value=value, old_url=page.old_url, new_url=page.new_url)
        if found not in flags:
            flags.append(found)

    for case in content.cases:
        for step in case.steps:
            if step.action is StepAction.goto:
                page = next((p for p in moved if _address(step.value) == _address(p.old_url)), None)
                if page:
                    flag(case.tc_id, "goto", step.value, page)
        for check in [*case.preconditions, *case.expected]:
            if check.check is CheckKind.url_contains:
                page = next((p for p in moved if check.value in p.old_url and check.value not in p.new_url), None)
                if page:
                    flag(case.tc_id, "url_contains", check.value, page)
    return flags


def compare(
    code_id: str,
    code_version: int,
    content: TestCodeContent,
    sources: Sequence[Inspection],
    rescans: Sequence[Inspection],
    *,
    margin: float,
    threshold: float,
    cited: Sequence[Inspection] = (),
) -> RepairContent:
    """`sources` and `rescans` hold one Inspection per page object, in the page objects' order. A member's
    old Finding is found by its own FindingRef, in `sources` or `cited` (the other Inspections that
    broken members of a repaired version cite, Story 8.5)."""
    known = {(i.inspection_id, f.finding_id): f for i in [*sources, *cited] for f in i.findings}
    pages: list[RepairPage] = []
    found: list[tuple[str, Member, Finding, list[tuple[Finding, RepairCandidate]]]] = []
    for po, source, rescan in zip(content.page_objects, sources, rescans, strict=True):
        pages.append(
            RepairPage(
                class_name=po.class_name,
                source_inspection_id=source.inspection_id,
                inspection_id=rescan.inspection_id,
                old_url=po.url,
                new_url=rescan.final_url or rescan.requested_url,
            )
        )
        for member in po.members:
            old = known[(member.finding.inspection_id, member.finding.finding_id)]
            found.append((po.class_name, member, old, _candidates(old, rescan)))

    claims = [_claim([c for _, c in pairs], margin, threshold) for *_, pairs in found]
    claimed = Counter((c.finding.inspection_id, c.finding.finding_id) for c in claims if c)

    members = []
    for (page, member, _old, pairs), claim in zip(found, claims, strict=True):
        status, chosen = MemberStatus.ambiguous if pairs else MemberStatus.missing, None
        if claim and claimed[(claim.finding.inspection_id, claim.finding.finding_id)] == 1:
            status, chosen = _choose(member, pairs[0][0], claim)
        members.append(
            RepairMember(
                name=member.name,
                page=page,
                status=status,
                old_finding=member.finding,
                old_locator=RepairLocator(strategy=member.strategy, args=dict(member.args)),
                candidates=[c for _, c in pairs],
                chosen=chosen,
                affected=_affected(content, member.name),
            )
        )

    considered = {(c.finding.inspection_id, c.finding.finding_id) for m in members for c in m.candidates}
    return RepairContent(
        code_id=code_id,
        code_version=code_version,
        pages=pages,
        members=members,
        new_elements=[
            _ref(rescan, f)
            for rescan in rescans
            for f in rescan.findings
            if (rescan.inspection_id, f.finding_id) not in considered
        ],
        flags=_flags(content, pages),
    )


def unrepaired(content: RepairContent) -> list[RepairMember]:
    """Members with nothing to point at once answers count (Story 8.4): missing ones, ambiguous ones that
    are unanswered, skipped or answered "none", and changed ones answered "none". Their cases are
    still affected."""
    return [m for m in content.members if m.resolution() is None]
