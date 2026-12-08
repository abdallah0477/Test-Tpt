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
"""

from contracts import (
    Basis,
    CheckKind,
    ExpectedResult,
    Finding,
    FindingRef,
    Inspection,
    Precondition,
    StepAction,
    TestCase,
    TestPlanContent,
    TestStep,
    Visibility,
)
from pydantic import ValidationError

from app.utils.agent_loop import LoopScope
from app.v1.test_design.schemas import DraftCase, DraftCheck, DraftPrecondition, PlanDraft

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


def _ref(inspection_id: str, finding_id: str | None) -> FindingRef | None:
    return FindingRef(inspection_id=inspection_id, finding_id=finding_id) if finding_id else None


def to_case(draft: DraftCase, tc_id: str, inspection: Inspection, findings: dict[str, Finding]) -> TestCase:
    """Build the stored TestCase; raises ValidationError when the shape breaks the contract."""
    ins = inspection.inspection_id
    page_url = inspection.final_url or inspection.requested_url
    return TestCase(
        tc_id=tc_id,
        title=draft.title.strip(),
        purpose=draft.text.strip(),
        preconditions=[
            Precondition(
                # without a check the precondition is free text: a stray finding_id is dropped, not an error
                target=_ref(ins, p.finding_id) if p.check is not None else None,
                description=p.description,
                check=p.check,
                attribute=_attribute(p.check, p.attribute),
                value=p.value,
                basis=precondition_basis(p, findings, page_url),
            )
            for p in draft.preconditions
        ],
        steps=[TestStep(action=s.action, target=_ref(ins, s.finding_id), value=s.value) for s in draft.steps],
        expected=[
            ExpectedResult(
                target=_ref(ins, e.finding_id),
                description=e.description,
                check=e.check,
                attribute=_attribute(e.check, e.attribute),
                value=e.value,
                basis=expected_basis(e, findings),
            )
            for e in draft.expected
        ],
    )


def build_content(draft: PlanDraft, inspection: Inspection, goal: str | None) -> TestPlanContent:
    """Plan content from a validated draft: tc_1, tc_2, ... in order, basis set by code."""
    findings = {f.finding_id: f for f in inspection.findings}
    cases = [to_case(c, f"tc_{i}", inspection, findings) for i, c in enumerate(draft.cases, start=1)]
    return TestPlanContent(inspection_id=inspection.inspection_id, goal=goal, cases=cases)


# ---------------------------------------------------------------- agent loop hook


def _schema_errors(exc: ValidationError) -> list[str]:
    return [e["msg"].removeprefix("Value error, ") for e in exc.errors()[:3]]


def case_problems(case: DraftCase, scope: LoopScope) -> list[str]:
    in_scope = scope.in_scope()
    known = {f.finding_id for f in scope.inspection.findings}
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
    for name, items in (("preconditions", case.preconditions), ("expected", case.expected)):
        for i, item in enumerate(items):
            if item.check is None:  # free-text precondition; its finding_id is dropped in to_case
                continue
            finding = target(f"{name}[{i}]", item.finding_id)
            if finding is not None and item.check is not None and (problem := check_problem(item.check, finding)):
                problems.append(f"{name}[{i}]: {problem}")
    if not problems:  # the stored contract's shape rules (goto has no target, fill needs a value, ...)
        try:
            to_case(case, "tc_1", scope.inspection, {f.finding_id: f for f in scope.inspection.findings})
        except ValidationError as exc:
            problems.extend(_schema_errors(exc))
    return problems


def check_draft(scope: LoopScope):
    """The `check` hook for agent_loop.run: problems per case, so only failing cases are retried or withheld."""

    def check(output: PlanDraft) -> list[tuple[str | None, int | None, str]]:
        # an empty `cases` list is already reported by the loop ("the answer contains no claims")
        return [("cases", i, problem) for i, case in enumerate(output.cases) for problem in case_problems(case, scope)]

    return check
