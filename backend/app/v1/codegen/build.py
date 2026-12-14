"""Approved plan + stored Inspection -> TestCodeContent (Story 6.1). Pure code, no model call.

One PageObject per Inspection; one member per distinct targeted Finding, in first-use order
(per case: preconditions, steps, expected). A member's locator is the Finding's best-ranked
stored candidate with match_count == 1, else its rank-1 candidate plus a `no_unique_locator`
warning. Warnings are recomputed on every read (`warnings()`), never stored.
A locator the tester swapped in the previous version (Story 6.5) is kept for the same FindingRef.
"""

from urllib.parse import urlsplit

from contracts import (
    CodeCase,
    CodeCheck,
    CodeStep,
    Finding,
    FindingRef,
    Inspection,
    LocatorCandidate,
    Member,
    PageObject,
    TestCodeContent,
    TestPlanContent,
)

from app.utils.code_render import MAX_IDENTIFIER, identifier, slug
from app.utils.errors import ApiError


def finding_kind(finding: Finding) -> str:
    """A short word for what the element is, used as the member name suffix."""
    tag, role, typ = finding.tag.lower(), (finding.role or "").lower(), (finding.type or "").lower()
    if tag == "a" or role == "link":
        return "link"
    if tag == "input" and typ in ("checkbox", "radio"):
        return typ
    if role in ("checkbox", "radio"):
        return role
    if tag == "button" or role == "button" or (tag == "input" and typ in ("submit", "button", "reset", "image")):
        return "button"
    if tag == "select" or role == "listbox":
        return "select"
    if tag in ("input", "textarea") or role in ("textbox", "searchbox", "combobox", "spinbutton"):
        return "input"
    if role == "heading" or tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
        return "heading"
    if tag == "img" or role == "img":
        return "image"
    return "element"


def member_text(finding: Finding) -> str:
    """accessible_name -> label -> attributes name / id / placeholder, suffixed by the kind."""
    attrs = finding.attributes
    sources = [finding.accessible_name, finding.label, attrs.get("name"), attrs.get("id"), attrs.get("placeholder")]
    kind = finding_kind(finding)
    base = next((s for s in (slug(x) for x in sources) if s), "")
    if not base:
        return ""
    if base == kind or base.endswith(f"_{kind}"):
        return base
    return f"{base[: MAX_IDENTIFIER - len(kind) - 1].rstrip('_')}_{kind}"


def best_candidate(finding: Finding) -> tuple[LocatorCandidate, bool]:
    """(candidate, unique): best-ranked with match_count == 1, else rank 1 and unique=False."""
    ranked = sorted(finding.locators, key=lambda c: c.rank)
    for candidate in ranked:
        if candidate.match_count == 1:
            return candidate, True
    return ranked[0], False


def page_names(url: str) -> tuple[str, str]:
    """(class_name, module) from the URL path's last segment; `/` is the home page."""
    segments = [s for s in urlsplit(url).path.split("/") if s]
    last = segments[-1] if segments else ""
    if "." in last.strip("."):
        last = last.rsplit(".", 1)[0]
    base = slug(last).removesuffix("_page")
    if base == "page":
        base = ""
    base = base or "home"
    if base[0].isdigit():
        base = f"n_{base}"
    base = base[: MAX_IDENTIFIER - len("_page")].rstrip("_")
    class_name = "".join(word.capitalize() for word in base.split("_")) + "Page"
    return class_name, f"{base}_page"


def _targets(plan: TestPlanContent) -> list[FindingRef]:
    seen: dict[str, FindingRef] = {}
    for case in plan.cases:
        for item in [*case.preconditions, *case.steps, *case.expected]:
            if item.target is not None:
                seen.setdefault(item.target.finding_id, item.target)
    return list(seen.values())


def build(
    tp_id: str,
    plan_version: int,
    plan: TestPlanContent,
    inspection: Inspection,
    previous: TestCodeContent | None = None,
) -> TestCodeContent:
    """`previous` is the latest stored code: its swapped locators are kept for Findings still targeted.

    Raises ApiError 422 `no_locator` when a targeted Finding has no stored candidate.
    """
    findings = {f.finding_id: f for f in inspection.findings}
    refs = _targets(plan)
    missing = [r.finding_id for r in refs if r.finding_id not in findings or not findings[r.finding_id].locators]
    if missing:
        raise ApiError(
            422,
            "no_locator",
            "some targeted Findings have no stored locator candidate",
            {"finding_ids": missing},
        )

    swaps = {
        (m.finding.inspection_id, m.finding.finding_id): m
        for po in (previous.page_objects if previous else [])
        for m in po.members
        if m.swapped
    }
    taken: set[str] = set()
    members: list[Member] = []
    names: dict[str, str] = {}
    for i, ref in enumerate(refs, start=1):
        finding = findings[ref.finding_id]
        name = identifier(member_text(finding), fallback=f"{finding_kind(finding)}_{i}", taken=taken)
        swap = swaps.get((ref.inspection_id, ref.finding_id))
        chosen = swap or best_candidate(finding)[0]
        members.append(
            Member(name=name, finding=ref, strategy=chosen.strategy, args=dict(chosen.args), swapped=swap is not None)
        )
        names[ref.finding_id] = name

    def member(ref: FindingRef | None) -> str | None:
        return None if ref is None else names[ref.finding_id]

    def code_check(item) -> CodeCheck:
        return CodeCheck(
            member=member(item.target),
            description=item.description,
            check=item.check,
            attribute=item.attribute,
            value=item.value,
        )

    test_names: set[str] = set()
    cases = []
    for case in plan.cases:
        cases.append(
            CodeCase(
                tc_id=case.tc_id,
                test_name=identifier(
                    f"test_{case.tc_id}_{slug(case.title)}", fallback=f"test_{case.tc_id}", taken=test_names
                ),
                title=case.title,
                purpose=case.purpose,
                notes=[p.description or "" for p in case.preconditions if p.check is None],
                preconditions=[code_check(p) for p in case.preconditions if p.check is not None],
                steps=[CodeStep(action=s.action, member=member(s.target), value=s.value) for s in case.steps],
                expected=[code_check(x) for x in case.expected],
            )
        )

    url = inspection.final_url or inspection.requested_url
    class_name, module = page_names(url)
    return TestCodeContent(
        tp_id=tp_id,
        plan_version=plan_version,
        inspection_id=inspection.inspection_id,
        page_objects=[PageObject(class_name=class_name, module=module, url=url, members=members)],
        cases=cases,
    )


def warnings(content: TestCodeContent, inspection: Inspection) -> list[dict[str, str]]:
    """`no_unique_locator` for each member whose stored candidate doesn't match exactly one element."""
    findings = {f.finding_id: f for f in inspection.findings}
    found = []
    for po in content.page_objects:
        for m in po.members:
            finding = findings.get(m.finding.finding_id)
            identity = (m.strategy.value, tuple(sorted(m.args.items())))
            match = next((c for c in (finding.locators if finding else []) if c.identity() == identity), None)
            if match is None or match.match_count != 1:
                found.append(
                    {
                        "code": "no_unique_locator",
                        "member": m.name,
                        "finding_id": m.finding.finding_id,
                        "message": f"no stored locator of {m.finding.finding_id} matches exactly one element",
                    }
                )
    return found
