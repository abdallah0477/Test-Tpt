"""A repair version + the code version it compared -> the repaired TestCodeContent (Story 8.5).

Pure code, no model call, nothing stored. Only where the page objects point changes (AD-17):

    a member with a resolution   its FindingRef and locator become the resolution's; it remembers the
                                 plan's FindingRef in `repaired_from` and loses any `broken` mark.
                                 An `unchanged` member only moves to the new Inspection.
    a member with none           missing, or ambiguous unanswered / skipped / "none", or changed
                                 answered "none": it keeps its FindingRef and locator, marked broken
    each page                    its Inspection id (and the top-level `inspection_id`) and `url` become
                                 the rescan's; it remembers the plan's Inspection in `repaired_from`

Class and module names, member names and cases stay as they are; `cases` is checked to be
canonical-JSON identical before anything is written.
"""

from contracts import (
    CaseToEdit,
    Member,
    PageObject,
    RepairContent,
    RepairMember,
    TestCodeContent,
    canonical_json,
)

from app.utils.errors import ApiError


def _identity(member: Member) -> tuple:
    return member.strategy.value, tuple(sorted(member.args.items()))


def _member(member: Member, repaired: RepairMember) -> Member:
    resolution = repaired.resolution()
    if resolution is None:
        return member.model_copy(update={"broken": True})
    moved = Member(
        name=member.name,
        finding=resolution.finding,
        strategy=resolution.locator.strategy,
        args=dict(resolution.locator.args),
        repaired_from=member.repaired_from or member.finding,
    )
    if _identity(moved) == _identity(member) and member.swapped:
        moved = moved.model_copy(update={"swapped": True})  # the tester's locator still holds
    return moved


def apply(code: TestCodeContent, repair: RepairContent) -> TestCodeContent:
    """The repaired content. Raises ApiError 409 `nothing_to_apply` when no locator, address or broken
    mark would change, and 409 `cases_changed` if the cases would (never expected)."""
    by_page = {p.class_name: p for p in repair.pages}
    by_member = {(m.page, m.name): m for m in repair.members}
    if set(by_page) != {po.class_name for po in code.page_objects}:
        raise ValueError("the repair does not compare this code's pages")
    pages = []
    for po in code.page_objects:
        page = by_page[po.class_name]
        members = [_member(m, by_member[(po.class_name, m.name)]) for m in po.members]
        pages.append(
            PageObject(
                class_name=po.class_name,
                module=po.module,
                url=page.new_url,
                members=members,
                inspection_id=None if po.inspection_id is None else page.inspection_id,
                repaired_from=po.repaired_from or code.inspection_id_of(po),
            )
        )
    repaired = TestCodeContent(
        tp_id=code.tp_id,
        plan_version=code.plan_version,
        inspection_id=by_page[code.page_objects[0].class_name].inspection_id,
        page_objects=pages,
        cases=code.cases,
    )
    if canonical_json(repaired.model_dump(mode="json")["cases"]) != canonical_json(
        code.model_dump(mode="json")["cases"]
    ):
        raise ApiError(409, "cases_changed", "applying the repair would change the cases; nothing was written")
    if _what_counts(repaired) == _what_counts(code):
        raise ApiError(
            409,
            "nothing_to_apply",
            "the repair changes no locator, page address or broken mark; nothing was written",
        )
    return repaired


def _what_counts(content: TestCodeContent) -> list:
    """What a test sees: each page's address and each member's locator and broken mark."""
    return [(po.url, [(m.name, _identity(m), m.broken) for m in po.members]) for po in content.page_objects]


def needs_plan_edit(code: TestCodeContent, repair: RepairContent) -> list[CaseToEdit]:
    """Cases maintenance can't fix: a flagged `goto` / `url_contains` value (an old address) or a use
    of a member left broken. They are listed, never edited."""
    found = [CaseToEdit(tc_id=f.tc_id, reason=f.kind, detail=f.value) for f in repair.flags]
    for m in repair.members:
        if m.resolution() is None:
            for tc_id in m.affected:
                found.append(CaseToEdit(tc_id=tc_id, reason="broken_member", detail=f"{m.page}.{m.name}"))
    order = {case.tc_id: i for i, case in enumerate(code.cases)}
    unique = list({(c.tc_id, c.reason, c.detail): c for c in found}.values())
    return sorted(unique, key=lambda c: order.get(c.tc_id, len(order)))
