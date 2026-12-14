"""Approved plan + stored Inspections -> TestCodeContent (Story 6.1). Pure code, no model call.

One PageObject per Inspection of the plan, the start page first (Story 6.8), with class and module
names unique across them; one member per distinct targeted (inspection, finding), in first-use order
(per case: preconditions, steps, expected), with names unique across all pages.
A member's locator is the Finding's best-ranked stored candidate with match_count == 1, else its
rank-1 candidate plus a `no_unique_locator` warning. Warnings are recomputed on every read
(`warnings()`), never stored.
A locator the tester swapped in the previous version (Story 6.5) is kept for the same FindingRef.
A repair applied to the previous version (Story 8.5) is kept the same way, by the plan's FindingRef
(`repaired_from`): the member keeps its new FindingRef and locator (or its `broken` mark), and a
repaired page keeps its new Inspection and address. A target newly planned on a repaired page has
no counterpart on the new page yet, so it is added on its plan FindingRef, marked broken, until a
rescan repairs it.
"""

from collections.abc import Sequence
from urllib.parse import urlsplit

from contracts import (
    CodeCase,
    CodeCheck,
    CodeStep,
    Finding,
    FindingRef,
    Inspection,
    Member,
    PageObject,
    TestCodeContent,
    TestPlanContent,
)

from app.utils.code_render import MAX_IDENTIFIER, identifier, slug
from app.utils.errors import ApiError
from app.utils.locator_choice import best_candidate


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


def unique_page_names(urls: list[str]) -> list[tuple[str, str]]:
    """page_names() of each address; a repeated class or module name gets a number suffix."""
    classes: set[str] = set()
    modules: set[str] = set()
    names = []
    for url in urls:
        class_name, module = page_names(url)
        base, n = module.removesuffix("_page"), 2
        while class_name in classes or module in modules:
            cut = base[: MAX_IDENTIFIER - len(f"_page_{n}")].rstrip("_")
            class_name = "".join(word.capitalize() for word in cut.split("_")) + f"Page{n}"
            module = f"{cut}_page_{n}"
            n += 1
        classes.add(class_name)
        modules.add(module)
        names.append((class_name, module))
    return names


Key = tuple[str, str]  # (inspection_id, finding_id): finding ids repeat across pages


def _key(ref: FindingRef) -> Key:
    return ref.inspection_id, ref.finding_id


def _targets(plan: TestPlanContent) -> list[FindingRef]:
    seen: dict[Key, FindingRef] = {}
    for case in plan.cases:
        for item in [*case.preconditions, *case.steps, *case.expected]:
            if item.target is not None:
                seen.setdefault(_key(item.target), item.target)
    return list(seen.values())


def build(
    tp_id: str,
    plan_version: int,
    plan: TestPlanContent,
    inspection: Inspection,
    previous: TestCodeContent | None = None,
    *,
    more: Sequence[Inspection] = (),
) -> TestCodeContent:
    """`inspection` is the start page, `more` the plan's further pages in order. `previous`
    is the latest stored code: its swapped locators are kept for Findings still targeted.

    Raises ApiError 422 `no_locator` when a targeted Finding has no stored candidate.
    """
    pages = [inspection, *more]
    findings = {(page.inspection_id, f.finding_id): f for page in pages for f in page.findings}
    refs = _targets(plan)
    missing = [r.finding_id for r in refs if _key(r) not in findings or not findings[_key(r)].locators]
    if missing:
        raise ApiError(
            422,
            "no_locator",
            "some targeted Findings have no stored locator candidate",
            {"finding_ids": missing},
        )

    kept = {
        _key(m.repaired_from or m.finding): m
        for po in (previous.page_objects if previous else [])
        for m in po.members
        if m.swapped or m.repaired_from is not None or m.broken
    }
    moved = {  # plan Inspection -> (new Inspection, new address) of each repaired page
        po.repaired_from: (previous.inspection_id_of(po), po.url)
        for po in (previous.page_objects if previous else [])
        if po.repaired_from is not None
    }
    taken: set[str] = set()
    members: dict[str, list[Member]] = {page.inspection_id: [] for page in pages}
    names: dict[Key, str] = {}
    for i, ref in enumerate(refs, start=1):
        finding = findings[_key(ref)]
        name = identifier(member_text(finding), fallback=f"{finding_kind(finding)}_{i}", taken=taken)
        keep = kept.get(_key(ref))
        if keep is not None:
            member = keep.model_copy(update={"name": name})
        else:
            chosen = best_candidate(finding)[0]
            member = Member(
                name=name,
                finding=ref,
                strategy=chosen.strategy,
                args=dict(chosen.args),
                broken=ref.inspection_id in moved,
            )
        members[ref.inspection_id].append(member)
        names[_key(ref)] = name

    def member(ref: FindingRef | None) -> str | None:
        return None if ref is None else names[_key(ref)]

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

    urls = [page.final_url or page.requested_url for page in pages]
    page_objects = []
    for page, url, (class_name, module) in zip(pages, urls, unique_page_names(urls), strict=True):
        own_id, address = moved.get(page.inspection_id, (page.inspection_id, url))
        page_objects.append(
            PageObject(
                class_name=class_name,
                module=module,
                url=address,
                members=members[page.inspection_id],
                inspection_id=own_id if len(pages) > 1 else None,
                repaired_from=page.inspection_id if page.inspection_id in moved else None,
            )
        )
    return TestCodeContent(
        tp_id=tp_id,
        plan_version=plan_version,
        inspection_id=moved.get(inspection.inspection_id, (inspection.inspection_id,))[0],
        page_objects=page_objects,
        cases=cases,
    )


def warnings(content: TestCodeContent, *inspections: Inspection) -> list[dict[str, str]]:
    """`no_unique_locator` for each member whose stored candidate doesn't match exactly one element;
    `broken_member` for each member an applied repair found no replacement for (Story 8.5).
    `inspections` must hold every Inspection the members cite (`cited_inspection_ids`)."""
    findings = {(page.inspection_id, f.finding_id): f for page in inspections for f in page.findings}
    found = []
    for po in content.page_objects:
        for m in po.members:
            if m.broken:
                found.append(
                    {
                        "code": "broken_member",
                        "member": m.name,
                        "finding_id": m.finding.finding_id,
                        "message": f"{m.name} was not found on the changed page; its tests fail until the plan "
                        "is edited",
                    }
                )
                continue
            finding = findings.get(_key(m.finding))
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
