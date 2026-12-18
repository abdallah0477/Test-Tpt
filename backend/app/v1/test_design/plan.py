"""Deterministic rules of Story 5.1: validate a draft against the Scope, then turn it into plan content.

- check_draft(scope) is the agent loop's `check` hook. A case breaks the rules when it
  targets a Finding outside the Scope, uses an action that doesn't fit the element
  (fill a button, select a text box, ...), has no step or no expected result, or has
  a shape the stored contract rejects (goto with a target, attribute_equals without
  an attribute, ...). Failing cases are retried, then withheld by the loop.
- basis is decided here, never by the model:
    observed     the Inspection already shows it to be true (static page state)
    assumption   everything else: free-text preconditions, things with no observed
                 target (messages, navigation), and state that only exists after an action
  `tester_confirmed` is only ever set by the tester (Stories 5.2, 5.3).
- build_content() assigns tc_1, tc_2, ... and turns finding_ids into FindingRefs.
- A plan may span several pages (Story 6.7). The draft's finding_ids are the page-unique ones of
  the LoopScope; every rule applies to each Finding with its own Inspection, and stored targets
  are keyed by (inspection, finding). A precondition with a check targets the start page only.
"""

import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urldefrag, urljoin

from contracts import (
    Basis,
    CheckKind,
    ExpectedResult,
    Finding,
    FindingRef,
    Inspection,
    PlanClarificationTurn,
    Precondition,
    StepAction,
    TestCase,
    TestPlanContent,
    TestStep,
    Visibility,
    new_id,
    utc_now,
)
from pydantic import ValidationError

from app.utils import store
from app.utils.agent_loop import LoopScope
from app.utils.code_render import unrenderable
from app.v1.test_design.schemas import (
    DraftCase,
    DraftCheck,
    DraftPrecondition,
    EditExpected,
    EditPlanRequest,
    EditPrecondition,
    EditTestCase,
    PlanDraft,
)

TEXT_INPUT_TYPES = {
    "text", "email", "password", "search", "tel", "url", "number",
    "date", "datetime-local", "month", "time", "week",
}  # fmt: skip


# ---------------------------------------------------------------- what an element supports


def _input_type(finding: Finding) -> str:
    return (finding.type or finding.attributes.get("type") or "text").lower()


def is_text_field(finding: Finding) -> bool:
    if finding.tag == "textarea" or finding.role in ("textbox", "searchbox"):
        return True
    if "contenteditable" in finding.attributes:
        return True
    return finding.tag == "input" and _input_type(finding) in TEXT_INPUT_TYPES


def is_select(finding: Finding) -> bool:
    return finding.tag == "select"


def is_checkable(finding: Finding, *, radio: bool = True) -> bool:
    kinds = {"checkbox", "switch"} | ({"radio"} if radio else set())
    if finding.role in kinds:
        return True
    return finding.tag == "input" and _input_type(finding) in kinds


def _what(finding: Finding) -> str:
    kind = finding.role or (f"{finding.tag} type={_input_type(finding)}" if finding.tag == "input" else finding.tag)
    return f"{finding.finding_id} ({kind})"


KEY_NAMES = {
    "Enter", "Tab", "Escape", "Space", "Backspace", "Delete", "Home", "End", "PageUp", "PageDown",
    "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Shift", "Control", "Alt", "Meta",
}  # fmt: skip


def is_key(value: str | None) -> bool:
    """A Playwright key: a key name, one character, or a combination such as Control+A."""
    parts = (value or "").split("+")
    return all(p in KEY_NAMES or len(p) == 1 for p in parts) and bool(value)


def action_problem(action: StepAction, finding: Finding) -> str | None:
    """Why `action` can't be done on this element, or None if it fits."""
    if action is StepAction.fill and not is_text_field(finding):
        return f"fill needs a text field or textarea; {_what(finding)} is not one"
    if action is StepAction.select and not is_select(finding):
        return f"select needs a <select>; {_what(finding)} is not one"
    if action is StepAction.check and not is_checkable(finding):
        return f"check needs a checkbox or radio; {_what(finding)} is not one"
    if action is StepAction.uncheck and not is_checkable(finding, radio=False):
        return f"uncheck needs a checkbox (a radio can't be unchecked); {_what(finding)} is not one"
    return None


def check_problem(check: CheckKind, finding: Finding) -> str | None:
    """Why `check` makes no sense on this element, or None."""
    if check in (CheckKind.checked, CheckKind.unchecked) and not is_checkable(finding):
        return f"{check} needs a checkbox or radio; {_what(finding)} is not one"
    if check is CheckKind.value_equals and not (is_text_field(finding) or is_select(finding)):
        return f"value_equals needs a text field or <select>; {_what(finding)} is not one"
    if check is CheckKind.text_contains and finding.tag in ("input", "textarea", "select"):
        return f"text_contains can't read a field's value; {_what(finding)} is a field: use value_equals or visible"
    return None


VALUE_CHECKS = (CheckKind.value_equals, CheckKind.text_contains)


def precondition_problem(
    finding_id: str | None,
    check: CheckKind | None,
    attribute: str | None,
    value: str | None,
    steps: list[tuple[StepAction, str | None, str | None]],
) -> str | None:
    """Why a precondition contradicts the case's own steps, or None: it checks the value that a
    fill/select step of the same case enters into the same Finding. `steps` is (action, finding_id, value)."""
    reads_value = check in VALUE_CHECKS or (check is CheckKind.attribute_equals and attribute == "value")
    if not reads_value or finding_id is None or value is None:
        return None
    for i, (action, step_finding_id, step_value) in enumerate(steps):
        if action in (StepAction.fill, StepAction.select) and step_finding_id == finding_id and step_value == value:
            return f"precondition checks the value steps[{i}] enters; check the field before it is filled, e.g. visible"
    return None


# ---------------------------------------------------------------- basis


def _disabled(finding: Finding) -> bool:
    return "disabled" in finding.attributes or finding.attributes.get("aria-disabled") == "true"


def holds_now(
    check: CheckKind, finding: Finding | None, attribute: str | None, value: str | None, page_url: str
) -> bool:
    """True when the Inspection shows the check to be true as the page was captured."""
    if check is CheckKind.url_contains:
        return finding is None and bool(value) and value in page_url
    if finding is None:
        return False
    if check is CheckKind.visible:
        return finding.visibility is Visibility.visible
    if check is CheckKind.hidden:
        return finding.visibility is Visibility.hidden
    if check is CheckKind.enabled:
        return not _disabled(finding)
    if check is CheckKind.disabled:
        return _disabled(finding)
    if check is CheckKind.checked:
        return is_checkable(finding) and "checked" in finding.attributes
    if check is CheckKind.unchecked:
        return is_checkable(finding) and "checked" not in finding.attributes
    if check is CheckKind.text_contains:
        texts = (finding.visible_text, finding.accessible_name, finding.label)
        return bool(value) and any(value in t for t in texts if t)
    if check is CheckKind.value_equals:
        return value is not None and finding.attributes.get("value", "") == value
    if check is CheckKind.attribute_equals:
        return attribute is not None and value is not None and finding.attributes.get(attribute) == value
    return False


def precondition_basis(item: DraftPrecondition, findings: dict[str, Finding], page_url: str) -> Basis:
    """Free text can't be verified, so a precondition without a check is always an assumption."""
    if item.check is None:
        return Basis.assumption
    finding = findings.get(item.finding_id) if item.finding_id else None
    observed = holds_now(item.check, finding, item.attribute, item.value, page_url)
    return Basis.observed if observed else Basis.assumption


def expected_basis(item: DraftCheck, findings: dict[str, Finding]) -> Basis:
    """Observed only for static state of an observed Finding. A result with no observed target
    (a message, a new URL) is something that only exists after the steps, so it is an assumption."""
    if item.finding_id is None:
        return Basis.assumption
    observed = holds_now(item.check, findings.get(item.finding_id), item.attribute, item.value, page_url="")
    return Basis.observed if observed else Basis.assumption


# ---------------------------------------------------------------- draft -> contract


def _attribute(check: CheckKind | None, attribute: str | None) -> str | None:
    """The attribute name matters only for attribute_equals; anything the model put elsewhere is cleared."""
    return attribute if check is CheckKind.attribute_equals else None


LATER_PAGE_PRECONDITION = (
    "a precondition is checked on the start page (page 1); check an element of page 1 or describe it in words"
)

_ADDRESS = re.compile(r"^(https?://|/)\S*$|^\S*\.(html?|php|aspx?|jsp)([?#/]\S*)?$", re.IGNORECASE)


def looks_like_address(value: str | None) -> bool:
    """A page address or file name such as success.html, /account or https://..., not text shown on the page."""
    return bool(value) and bool(_ADDRESS.match(value.strip()))


def address_problem(check: CheckKind | None, value: str | None) -> str | None:
    if check is CheckKind.text_contains and looks_like_address(value):
        return f"{value!r} is a page address, not text shown on the page: use url_contains with no finding_id"
    return None


def unreachable_page(page: int, earlier_pages: set[int]) -> str | None:
    """Every test starts on page 1; page n is only reached by a step on page n-1 (Story 6.7)."""
    if page <= 1 or page in earlier_pages or page - 1 in earlier_pages:
        return None
    return (
        f"this is on page {page}, but the test starts on page 1 and no earlier step acts on page {page - 1}: "
        f"first add the steps on page {page - 1} that lead to page {page} (for example fill the form and click "
        "its button)"
    )


def _page_url(inspection: Inspection) -> str:
    return inspection.final_url or inspection.requested_url


def to_case(draft: DraftCase, tc_id: str, scope: LoopScope) -> TestCase:
    """Build the stored TestCase; raises ValidationError when the shape breaks the contract."""
    findings = scope.known()
    page_url = _page_url(scope.inspection)

    def ref(model_id: str | None) -> FindingRef | None:
        return scope.ref(model_id) if model_id else None

    return TestCase(
        tc_id=tc_id,
        title=draft.title.strip(),
        purpose=draft.text.strip(),
        preconditions=[
            Precondition(
                # without a check the precondition is free text: a stray finding_id is dropped, not an error
                target=ref(p.finding_id) if p.check is not None else None,
                description=p.description,
                check=p.check,
                attribute=_attribute(p.check, p.attribute),
                value=p.value,
                basis=precondition_basis(p, findings, page_url),
            )
            for p in draft.preconditions
        ],
        steps=[TestStep(action=s.action, target=ref(s.finding_id), value=s.value) for s in draft.steps],
        expected=[
            ExpectedResult(
                target=ref(e.finding_id),
                description=e.description,
                check=e.check,
                attribute=_attribute(e.check, e.attribute),
                value=e.value,
                basis=expected_basis(e, findings),
            )
            for e in draft.expected
        ],
    )


def build_content(draft: PlanDraft, scope: LoopScope, goal: str | None) -> TestPlanContent:
    """Plan content from a validated draft: tc_1, tc_2, ... in order, basis set by code."""
    drafts = settled(draft.cases, scope)
    cases = [to_case(c, f"tc_{i}", scope) for i, c in enumerate(drafts, start=1)]
    return TestPlanContent(
        inspection_id=scope.inspection.inspection_id,
        more_inspection_ids=[p.inspection.inspection_id for p in scope.more],
        goal=goal,
        cases=cases,
    )


# ---------------------------------------------------------------- agent loop hook


def _schema_errors(exc: ValidationError) -> list[str]:
    return [e["msg"].removeprefix("Value error, ") for e in exc.errors()[:3]]


def case_problems(case: DraftCase, scope: LoopScope) -> list[str]:
    in_scope = scope.in_scope()
    known = scope.known()
    page_of = scope.page_numbers()
    problems: list[str] = []
    if not case.title.strip():
        problems.append("the case needs a title")
    if not case.steps:
        problems.append("the case needs at least one step")
    if not case.expected:
        problems.append("the case needs at least one expected result")

    def target(where: str, finding_id: str | None) -> Finding | None:
        if finding_id is None:
            return None
        if finding_id not in in_scope:
            reason = "is not in the Scope" if finding_id in known else "is not a Finding of this Inspection"
            problems.append(f"{where}: {finding_id} {reason}; use only finding_ids from the findings data")
            return None
        return in_scope[finding_id]

    for i, step in enumerate(case.steps):
        if step.action is StepAction.press and not is_key(step.value):
            problems.append(f"steps[{i}]: press needs a key name such as Enter or Tab, not {step.value!r}")
        finding = target(f"steps[{i}]", step.finding_id)
        if finding is not None and (problem := action_problem(step.action, finding)):
            problems.append(f"steps[{i}]: {problem}")
    if page_of and not any(s.action is StepAction.goto for s in case.steps):
        acted: set[int] = set()
        for i, step in enumerate(case.steps):
            page = page_of.get(step.finding_id, 1) if step.finding_id else 1
            if step.finding_id in in_scope and (problem := unreachable_page(page, acted)):
                problems.append(f"steps[{i}]: {problem}")
            acted.add(page)
        for i, item in enumerate(case.expected):
            if item.finding_id in in_scope and (problem := unreachable_page(page_of.get(item.finding_id, 1), acted)):
                problems.append(f"expected[{i}]: {problem}")
    draft_steps = [(s.action, s.finding_id, s.value) for s in case.steps]
    for name, items in (("preconditions", case.preconditions), ("expected", case.expected)):
        for i, item in enumerate(items):
            if item.check is None:  # free-text precondition; its finding_id is dropped in to_case
                continue
            if problem := address_problem(item.check, item.value):
                problems.append(f"{name}[{i}]: {problem}")
            finding = target(f"{name}[{i}]", item.finding_id)
            if name == "preconditions" and finding is not None and page_of.get(item.finding_id, 1) > 1:
                problems.append(f"{name}[{i}]: {LATER_PAGE_PRECONDITION}")
            if finding is not None and item.check is not None and (problem := check_problem(item.check, finding)):
                problems.append(f"{name}[{i}]: {problem}")
            if name == "preconditions" and (
                problem := precondition_problem(item.finding_id, item.check, item.attribute, item.value, draft_steps)
            ):
                problems.append(f"{name}[{i}]: {problem}")
    if not problems:  # the stored contract's shape rules (goto has no target, fill needs a value, ...)
        try:
            to_case(case, "tc_1", scope)
        except ValidationError as exc:
            problems.extend(_schema_errors(exc))
    return problems


_LEAVING_ACTIONS = (StepAction.click, StepAction.press)
_STATIC_CHECKS = (CheckKind.visible, CheckKind.hidden, CheckKind.enabled, CheckKind.disabled)


_HREF = re.compile(r'^a\[href="([^"]+)"\]$')


def _hrefs(finding: Finding) -> list[str]:
    """The link's href, as the extractor's css candidate a[href="..."] records it."""
    if finding.tag != "a":
        return []
    return [m.group(1) for loc in finding.locators if (m := _HREF.match(str(loc.args.get("selector", ""))))]


def _same_page(url: str) -> str:
    """A URL without its query and fragment, to compare pages."""
    return urldefrag(url)[0].split("?", 1)[0].rstrip("/")


@dataclass(frozen=True)
class Navigation:
    """What a multi-page draft shows about its pages: each model id's page, each page's URL, and where a click
    (or key press) leads, learnt from the draft itself (a case whose next step acts on another page). Empty for
    a one-page plan, whose rules don't change."""

    page_of: dict[str, int]
    urls: dict[int, str]
    moves: dict[str, int]

    @classmethod
    def of(cls, cases: list[DraftCase], scope: LoopScope, stored: list[TestCase] = ()) -> "Navigation":
        page_of = scope.page_numbers()
        urls = {n: p.inspection.final_url or p.inspection.requested_url for n, p in enumerate(scope.pages, start=1)}
        moves: dict[str, int] = {}
        if page_of:  # a link whose href is one of the plan's pages (from its own css locator candidate)
            by_url = {_same_page(url): n for n, url in urls.items()}
            for model_id, finding in scope.in_scope().items():
                base = urls.get(page_of.get(model_id, 1), "")
                for href in _hrefs(finding):
                    if (n := by_url.get(_same_page(urljoin(base, href)))) is not None:
                        moves[model_id] = n
        runs = [[(s.action, s.finding_id) for s in c.steps] for c in cases]
        runs += [[(s.action, scope.model_id(s.target) if s.target else None) for s in c.steps] for c in stored]
        for steps in runs if page_of else []:
            for (action, finding_id), (_, after) in zip(steps, steps[1:], strict=False):
                if action not in _LEAVING_ACTIONS or not finding_id or not after:
                    continue
                here, there = page_of.get(finding_id, 1), page_of.get(after, 1)
                if here != there:
                    moves.setdefault(finding_id, there)
        return cls(page_of, urls if page_of else {}, moves)

    def page(self, finding_id: str) -> int:
        return self.page_of.get(finding_id, 1)

    def end(self, case: DraftCase) -> tuple[int, str] | None:
        """(the page the case ends on, why it is known), when the draft shows it."""
        if not self.page_of or not case.steps:
            return None
        last = case.steps[-1]
        if last.finding_id in self.moves:
            return self.moves[last.finding_id], f"the last step ({last.action.value} {last.finding_id}) leads to"
        for item in case.expected:
            if item.check is CheckKind.url_contains and item.value:
                pages = [n for n, url in self.urls.items() if item.value.strip() in url]
                if len(pages) == 1:
                    return pages[0], f"the address check {item.value!r} says the test ends on"
        return None

    def movable(self, case: DraftCase, item: DraftCheck, now: int) -> bool:
        """A static check of a page-1 element no step touches: as true before the first step."""
        return (
            now != 1
            and item.finding_id is not None
            and self.page(item.finding_id) == 1
            and item.finding_id not in {s.finding_id for s in case.steps}
            and item.check in _STATIC_CHECKS
        )


def left_page_problems(case: DraftCase, nav: Navigation) -> list[str]:
    """Expected results are checked after the last step: elements of a page the test has left are gone."""
    if (end := nav.end(case)) is None:
        return []
    now, why = end
    problems = []
    for i, item in enumerate(case.expected):
        if not item.finding_id or nav.page(item.finding_id) == now:
            continue
        fix = (
            f"it is true before the first step, so move it to `preconditions`, and check page {now} in `expected` "
            "(an element, text on it, or the address with url_contains)"
            if nav.movable(case, item, now)
            else f"check an element of page {now}, text on it, or the address with url_contains"
        )
        problems.append(
            f"expected[{i}]: {why} page {now}, so this element of page {nav.page(item.finding_id)} is gone when "
            f"expected results are checked: {fix}"
        )
    return problems


def settle(case: DraftCase, nav: Navigation) -> DraftCase:
    """Move an expected result the end page makes uncheckable to the preconditions, when that is the same test
    (Navigation.movable). Kept when it is the case's only expected result: left_page_problems reports it."""
    if (end := nav.end(case)) is None:
        return case
    now = end[0]
    keep = [e for e in case.expected if not nav.movable(case, e, now)]
    moved = [e for e in case.expected if nav.movable(case, e, now)]
    if not moved or not keep:
        return case
    before = [
        DraftPrecondition(
            description=e.description, finding_id=e.finding_id, check=e.check, attribute=e.attribute, value=e.value
        )
        for e in moved
    ]
    return case.model_copy(update={"preconditions": [*case.preconditions, *before], "expected": keep})


def settled(cases: list[DraftCase], scope: LoopScope, stored: list[TestCase] = ()) -> list[DraftCase]:
    nav = Navigation.of(cases, scope, stored)
    return [settle(c, nav) for c in cases]


def check_draft(scope: LoopScope):
    """The `check` hook for agent_loop.run: problems per case, so only failing cases are retried or withheld."""

    def check(output: PlanDraft) -> list[tuple[str | None, int | None, str]]:
        # an empty `cases` list is already reported by the loop ("the answer contains no claims")
        nav = Navigation.of(output.cases, scope)
        return [
            ("cases", i, problem)
            for i, case in enumerate(settle(c, nav) for c in output.cases)
            for problem in case_problems(case, scope) + left_page_problems(case, nav)
        ]

    return check


# ---------------------------------------------------------------- edit path (Story 5.2)
#
# PUT /plans/{tp_id} replaces the whole plan content. Target/action fit reuses action_problem,
# check_problem and holds_now exactly as above, generalized to every Finding of the plan's
# Inspections instead of just the Scopes. `basis` is recomputed here too: a client can only claim
# tester_confirmed or assumption; `observed` is always decided by holds_now(), win or lose.

_TC_NUMBER = re.compile(r"^tc_(\d+)$")


def _case_number(tc_id: str) -> int:
    m = _TC_NUMBER.match(tc_id)
    return int(m.group(1)) if m else 0


def max_case_number(tp_id: str) -> int:
    """Highest tc_id number ever used in any stored version of this plan, so a deleted id is never reused."""
    highest = 0
    for version in store.list_versions("test_plan", tp_id):
        envelope = store.read_version("test_plan", tp_id, version)
        for case in envelope.content.get("cases", []):
            highest = max(highest, _case_number(case.get("tc_id", "")))
    return highest


Findings = dict[tuple[str, str], Finding]  # (inspection_id, finding_id) -> Finding of the plan's pages


def _resolve_target(findings: Findings, ref: FindingRef | None) -> tuple[Finding | None, str | None]:
    """The Finding a target names, or why it can't be resolved."""
    if ref is None:
        return None, None
    if ref.inspection_id not in {inspection_id for inspection_id, _ in findings}:
        return None, f"{ref.finding_id} belongs to another Inspection"
    finding = findings.get((ref.inspection_id, ref.finding_id))
    if finding is None:
        return None, f"{ref.finding_id} is not a Finding of this Inspection"
    return finding, None


def recomputed_basis(
    client_basis: Basis,
    check: CheckKind | None,
    finding: Finding | None,
    attribute: str | None,
    value: str | None,
    page_url: str,
) -> Basis:
    """`observed` is proof, never a claim: holds_now() proving true wins over whatever the client sent;
    a client claim of `observed` that holds_now() can't prove is rejected."""
    if check is not None and holds_now(check, finding, attribute, value, page_url):
        return Basis.observed
    if client_basis is Basis.observed:
        raise ValueError("basis observed is set by code only")
    return client_basis


def _key(ref: FindingRef | None) -> str | None:
    return f"{ref.inspection_id}/{ref.finding_id}" if ref else None


def build_edit_case(
    draft: EditTestCase, tc_id: str, inspections: list[Inspection], findings: Findings
) -> tuple[TestCase | None, list[dict]]:
    """The stored TestCase for one edited case, or the problems that block it ({tc_id, path, message})."""
    problems: list[dict] = []

    def problem(path: str, message: str) -> None:
        problems.append({"tc_id": tc_id, "path": path, "message": message})

    if not draft.title.strip():
        problem("title", "the case needs a title")
    if not draft.steps:
        problem("steps", "the case needs at least one step")
    if not draft.expected:
        problem("expected", "the case needs at least one expected result")

    page_url = _page_url(inspections[0])
    start_id = inspections[0].inspection_id

    steps: list[TestStep] = []
    for i, step in enumerate(draft.steps):
        path = f"steps[{i}]"
        if step.action is StepAction.press and not is_key(step.value):
            problem(path, f"press needs a key name such as Enter or Tab, not {step.value!r}")
        finding, err = _resolve_target(findings, step.target)
        if err:
            problem(path, err)
        elif finding is not None and (fit := action_problem(step.action, finding)):
            problem(path, fit)
        try:
            steps.append(TestStep(action=step.action, target=step.target, value=step.value))
        except ValidationError as exc:
            for e in exc.errors()[:1]:
                problem(path, e["msg"].removeprefix("Value error, "))

    step_refs = [(s.action, _key(s.target), s.value) for s in draft.steps]

    def build_checks(
        name: str, items: list[EditPrecondition] | list[EditExpected], model_cls: type, basis_page_url: str
    ) -> list:
        built = []
        for i, item in enumerate(items):
            path = f"{name}[{i}]"
            finding, err = _resolve_target(findings, item.target)
            if err:
                problem(path, err)
            elif item.check is not None and finding is not None and (fit := check_problem(item.check, finding)):
                problem(path, fit)
            if name == "preconditions" and finding is not None and item.target.inspection_id != start_id:
                problem(path, LATER_PAGE_PRECONDITION)
                continue
            if name == "preconditions" and (
                fit := precondition_problem(_key(item.target), item.check, item.attribute, item.value, step_refs)
            ):
                problem(path, fit)
            try:
                basis = recomputed_basis(item.basis, item.check, finding, item.attribute, item.value, basis_page_url)
            except ValueError as exc:
                problem(path, str(exc))
                continue
            try:
                built.append(
                    model_cls(
                        target=item.target,
                        description=item.description,
                        check=item.check,
                        attribute=item.attribute,
                        value=item.value,
                        basis=basis,
                    )
                )
            except ValidationError as exc:
                for e in exc.errors()[:1]:
                    problem(path, e["msg"].removeprefix("Value error, "))
        return built

    preconditions = build_checks("preconditions", draft.preconditions, Precondition, page_url)
    expected = build_checks("expected", draft.expected, ExpectedResult, "")

    if problems:
        return None, problems

    try:
        case = TestCase(
            tc_id=tc_id,
            title=draft.title.strip(),
            purpose=(draft.purpose or "").strip(),
            preconditions=preconditions,
            steps=steps,
            expected=expected,
        )
    except ValidationError as exc:
        return None, [
            {"tc_id": tc_id, "path": "cases", "message": e["msg"].removeprefix("Value error, ")}
            for e in exc.errors()[:3]
        ]
    return case, []


def apply_edit(
    body: EditPlanRequest, tp_id: str, inspections: list[Inspection], latest: TestPlanContent
) -> tuple[TestPlanContent | None, list[dict]]:
    """The edited TestPlanContent, or the problems that block it. `inspections` are latest's pages,
    start page first. The pages and `goal` are always copied from vN; tc_ids are resolved/assigned
    here, in request order."""
    findings = {(i.inspection_id, f.finding_id): f for i in inspections for f in i.findings}
    known_ids = {c.tc_id for c in latest.cases}
    next_number = max_case_number(tp_id) + 1
    seen: set[str] = set()
    problems: list[dict] = []
    cases: list[TestCase] = []

    for i, draft in enumerate(body.cases):
        path = f"cases[{i}]"
        if draft.tc_id is not None:
            if draft.tc_id not in known_ids:
                message = f"{draft.tc_id} is not a case of this plan"
                problems.append({"tc_id": draft.tc_id, "path": path, "message": message})
                continue
            tc_id = draft.tc_id
        else:
            tc_id = f"tc_{next_number}"
            next_number += 1
        if tc_id in seen:
            problems.append({"tc_id": tc_id, "path": path, "message": f"duplicate tc_id {tc_id}"})
            continue
        seen.add(tc_id)
        case, case_problems = build_edit_case(draft, tc_id, inspections, findings)
        if case_problems:
            problems.extend(case_problems)
        elif case is not None:
            cases.append(case)

    if problems:
        return None, problems

    try:
        content = TestPlanContent(
            inspection_id=latest.inspection_id,
            more_inspection_ids=latest.more_inspection_ids,
            goal=latest.goal,
            cases=cases,
        )
    except ValidationError as exc:
        return None, [
            {"tc_id": None, "path": "cases", "message": e["msg"].removeprefix("Value error, ")}
            for e in exc.errors()[:5]
        ]
    return content, []


# ---------------------------------------------------------------- clarification (Story 5.3)
#
# "Open assumptions" are every precondition/expected result of the latest version with
# basis == assumption, in case order (preconditions before expected), excluding any {tc_id, path}
# whose most recent clarification turn is a skip. Code always picks the first one -- never the
# client, never the model. Answering an open assumption builds one EditPlanRequest internally and
# calls apply_edit()/build_edit_case() above: it is not a second, narrower rewrite of that logic.

ClarificationReason = Literal["assumption", "not_renderable"]

_ITEM_PATH = re.compile(r"^(preconditions|expected)\[(\d+)\]$")


@dataclass
class OpenAssumption:
    tc_id: str
    path: str
    item: Precondition | ExpectedResult


def open_assumptions(content: TestPlanContent) -> list[OpenAssumption]:
    """Every precondition/expected result with basis assumption, in case order."""
    found: list[OpenAssumption] = []
    for case in content.cases:
        for i, p in enumerate(case.preconditions):
            if p.basis is Basis.assumption:
                found.append(OpenAssumption(case.tc_id, f"preconditions[{i}]", p))
        for i, e in enumerate(case.expected):
            if e.basis is Basis.assumption:
                found.append(OpenAssumption(case.tc_id, f"expected[{i}]", e))
    return found


def _skipped_keys(turns: list[PlanClarificationTurn]) -> set[tuple[str, str]]:
    """{tc_id, path} pairs whose most recent turn (last in the stored, oldest-first list) is a skip."""
    latest: dict[tuple[str, str], bool] = {}
    for turn in turns:
        latest[(turn.tc_id, turn.path)] = turn.skipped
    return {key for key, skipped in latest.items() if skipped}


def next_open_assumption(content: TestPlanContent, turns: list[PlanClarificationTurn]) -> OpenAssumption | None:
    """Code's deterministic pick: the first open assumption not excluded by a skipped turn."""
    excluded = _skipped_keys(turns)
    for item in open_assumptions(content):
        if (item.tc_id, item.path) not in excluded:
            return item
    return None


def next_unrenderable(content: TestPlanContent, turns: list[PlanClarificationTurn]) -> OpenAssumption | None:
    """Story 6.2's pick, used only when no open assumption is left: the first check that
    code_render.unrenderable() lists (the same rule codegen refuses with 409 not_renderable),
    not excluded by a skipped turn."""
    excluded = _skipped_keys(turns)
    for found in unrenderable(content):
        key = (found["tc_id"], found["path"])
        item = resolve_item(content, *key)
        if key not in excluded and item is not None:
            return OpenAssumption(found["tc_id"], found["path"], item)
    return None


def unrenderable_question(tc_id: str, case_title: str, item: Precondition | ExpectedResult) -> str:
    """The code-built question for an untargeted visible/hidden check with no text (no model call).
    Plan text is quoted as data only."""
    if item.check is CheckKind.hidden:
        state, ask = "hidden", "should not be shown"
    else:
        state, ask = "visible", "does the page show"
    return (
        f'{tc_id} "{case_title}" expects "{item.description or item.check}" to be {state} on the page, '
        f"but no text was given to look for. What exact text {ask}?"
    )


def resolve_item(content: TestPlanContent, tc_id: str, path: str) -> Precondition | ExpectedResult | None:
    """The item a stored turn targets, or None when it no longer resolves in `content`
    (the case was deleted, or the item was removed)."""
    case = next((c for c in content.cases if c.tc_id == tc_id), None)
    if case is None:
        return None
    m = _ITEM_PATH.match(path)
    if not m:
        return None
    items = case.preconditions if m.group(1) == "preconditions" else case.expected
    index = int(m.group(2))
    return items[index] if 0 <= index < len(items) else None


def clarification_path(tp_id: str) -> str:
    return f"artifacts/test_plan/{tp_id}/clarification.json"


def load_turns(tp_id: str) -> list[PlanClarificationTurn]:
    """Every stored turn of this plan, oldest first."""
    if not store.exists(clarification_path(tp_id)):
        return []
    data = store.read_json(clarification_path(tp_id))
    return [PlanClarificationTurn.model_validate(t) for t in data.get("turns", [])]


def add_turn(
    tp_id: str, question: str, item: OpenAssumption, reason: ClarificationReason = "assumption"
) -> PlanClarificationTurn:
    """Persist a new, unanswered turn for the item code targeted. update_json's rev counter is
    turn bookkeeping only, not a content version (not store.append_version)."""
    turn = PlanClarificationTurn(
        clr_id=new_id("clr"),
        tc_id=item.tc_id,
        path=item.path,
        reason=reason,
        target=item.item.target,
        question=question,
    )

    def change(current: dict) -> dict:
        turns = current.get("turns", [])
        turns.append(turn.model_dump(mode="json"))
        return {"turns": turns}

    store.update_json(clarification_path(tp_id), change, expected_rev=None)
    return turn


def find_turn(tp_id: str, clr_id: str) -> PlanClarificationTurn | None:
    return next((t for t in load_turns(tp_id) if t.clr_id == clr_id), None)


def close_turn(tp_id: str, clr_id: str, *, answer: str | None, skipped: bool) -> PlanClarificationTurn:
    """Mark a stored turn answered or skipped. The caller must have already checked it is still open."""
    result: PlanClarificationTurn | None = None

    def change(current: dict) -> dict:
        nonlocal result
        turns = current.get("turns", [])
        for raw in turns:
            if raw.get("clr_id") == clr_id:
                turn = PlanClarificationTurn.model_validate(raw)
                turn.answer = answer
                turn.skipped = skipped
                turn.answered_at = utc_now()
                result = turn
                raw.clear()
                raw.update(turn.model_dump(mode="json"))
                break
        return {"turns": turns}

    store.update_json(clarification_path(tp_id), change, expected_rev=None)
    if result is None:
        raise ValueError(f"clarification turn {clr_id} is not stored for {tp_id}")
    return result


def _moved(old: list, new: list) -> dict[int, int]:
    """old index -> new index of the same check after an edit; a removed check has no entry.

    Several checks can share an element, kind and value and differ only in their wording, so the
    wording identifies one. A reworded check is recognised only in its old place with everything
    else unchanged: a turn that is dropped can be asked again, one on the wrong check can't be seen."""

    def whole(x) -> tuple:
        return (_key(x.target), x.check, x.attribute, x.value, x.description)

    pairs: dict[int, int] = {}
    for same in (lambda x: (*whole(x), x.basis), whole, lambda x: (_key(x.target), x.description)):
        for i, before in enumerate(old):
            if i in pairs or (before.target is None and not before.description):
                continue
            for j, after in enumerate(new):
                if j not in pairs.values() and same(before) == same(after):
                    pairs[i] = j
                    break
    for i, before in enumerate(old):
        if i not in pairs and i < len(new) and i not in pairs.values() and whole(before)[:4] == whole(new[i])[:4]:
            pairs[i] = i
    return pairs


def remap_turns(tp_id: str, old: TestPlanContent, new: TestPlanContent) -> None:
    """Keep each clarification turn on its check after an edit. Turns are addressed by position
    ("expected[1]"), and the editor can add and remove checks: without this an open question
    would move to a neighbour and its answer would rewrite the wrong check. The turn of a check
    removed from a surviving case is dropped; a removed case's turns stay (tc_ids are never
    reused, so they can't reach another check)."""
    if not store.exists(clarification_path(tp_id)):
        return

    def sections(content: TestPlanContent) -> dict[tuple[str, str], list]:
        return {
            (case.tc_id, kind): items
            for case in content.cases
            for kind, items in (("preconditions", case.preconditions), ("expected", case.expected))
        }

    before, after = sections(old), sections(new)
    moves = {key: _moved(items, after.get(key, [])) for key, items in before.items()}

    def change(current: dict) -> dict:
        kept = []
        for turn in current.get("turns", []):
            m = _ITEM_PATH.match(turn["path"])
            key, index = (turn["tc_id"], m.group(1)), int(m.group(2))
            if turn["tc_id"] not in {tc_id for tc_id, _ in after}:
                kept.append(turn)
            elif index in moves.get(key, {}):
                kept.append({**turn, "path": f"{key[1]}[{moves[key][index]}]"})
        return {"turns": kept}

    store.update_json(clarification_path(tp_id), change, expected_rev=None)


def _to_edit_check(item: Precondition | ExpectedResult, model_cls: type) -> EditPrecondition:
    return model_cls(
        target=item.target,
        description=item.description,
        check=item.check,
        attribute=item.attribute,
        value=item.value,
        basis=item.basis,
    )


def _to_edit_case(case: TestCase) -> EditTestCase:
    """A latest-version TestCase as an EditTestCase, unchanged -- the reverse of build_edit_case."""
    return EditTestCase(
        tc_id=case.tc_id,
        title=case.title,
        purpose=case.purpose,
        preconditions=[_to_edit_check(p, EditPrecondition) for p in case.preconditions],
        steps=list(case.steps),
        expected=[_to_edit_check(e, EditExpected) for e in case.expected],
    )


def build_answer_edit(
    content: TestPlanContent, tc_id: str, path: str, text: str, reason: ClarificationReason = "assumption"
) -> EditPlanRequest:
    """One EditPlanRequest with the targeted item's description replaced by the tester's wording
    and basis claimed as tester_confirmed; apply_edit() recomputes basis as usual, so holds_now()
    proving it true still wins (upgrading it to observed).

    For a `not_renderable` turn (Story 6.2) the answer is the exact text to look for, so it
    becomes the check's `value` instead, and `description`/`check` stay as they are.

    Only `description` takes the tester's words -- `check`/`attribute`/`value` are left exactly as
    the model proposed them. Overwriting `value` with free-text wording would be fine for a
    checkless, free-text precondition, but would corrupt a value-bearing check (e.g. text_contains,
    attribute_equals): the comparison value would become a sentence of prose instead of the string
    actually being checked for.
    """
    m = _ITEM_PATH.match(path)
    if not m:
        raise ValueError(f"invalid clarification path: {path}")
    kind, index = m.group(1), int(m.group(2))
    cases = []
    for case in content.cases:
        edit_case = _to_edit_case(case)
        if case.tc_id == tc_id:
            items = edit_case.preconditions if kind == "preconditions" else edit_case.expected
            if reason == "not_renderable":
                items[index].value = text
            else:
                items[index].description = text
            items[index].basis = Basis.tester_confirmed
        cases.append(edit_case)
    return EditPlanRequest(cases=cases)
