"""Deterministic rules of Story 7.3: what a revision of one test case may change, and its open proposals.

A revision may change values, descriptions and steps and may add checks. It may not remove a
precondition or expected result, change its target or check kind, or empty the text it looks for:
only the tester removes a check, in the editor. Title and purpose are the tester's and are kept.

merge() pairs the draft with the current case. An item that is the same keeps its stored form and
basis; every changed or added precondition or expected result is an `assumption`, even when the
page already shows it. Checks keep their positions (added ones go last), so the
{tc_id, path} of a clarification turn still names the same item.
"""

from difflib import SequenceMatcher

from contracts import (
    Basis,
    CaseChange,
    CheckKind,
    ExpectedResult,
    PlanProposal,
    Precondition,
    TestCase,
    TestPlanContent,
    TestStep,
)
from contracts.models import VALUE_ACTIONS, VALUE_CHECKS

from app.utils import store
from app.utils.agent_loop import LoopScope
from app.v1.test_design import plan
from app.v1.test_design.schemas import EditPlanRequest, RevisionDraft

Check = Precondition | ExpectedResult

# ---------------------------------------------------------------- comparing


def _identity(item: Check) -> tuple:
    """What a revision must keep of a check."""
    target = (item.target.inspection_id, item.target.finding_id) if item.target else None
    return (target, item.check, item.attribute)


def _value(item: Check) -> str:
    """The value, when the check reads one (a state check of an element ignores it)."""
    untargeted_text = item.target is None and item.check in (CheckKind.visible, CheckKind.hidden)
    return (item.value or "") if item.check in VALUE_CHECKS or untargeted_text else ""


def _text(item: Check) -> str:
    """The description, when it says what is checked (without a target); else it is only a comment."""
    if item.target is not None or item.check is CheckKind.url_contains:
        return ""
    return (item.description or "").strip()


def _content(item: Check) -> tuple:
    return (*_identity(item), _value(item), _text(item))


def _pair(old: list, new: list) -> dict[int, int]:
    """old index -> new index, among items of the same identity: identical ones first."""
    pairs: dict[int, int] = {}
    for key in (_content, lambda x: (_identity(x), _value(x)), lambda x: (_identity(x), _text(x)), _identity):
        for i, before in enumerate(old):
            if i in pairs:
                continue
            for j, after in enumerate(new):
                if j not in pairs.values() and key(before) == key(after):
                    pairs[i] = j
                    break
    return pairs


def _named(section: str, index: int, item: Check) -> str:
    what = f"check={item.check.value}" if item.check else "free text"
    if item.target:
        what += f" of {item.target.finding_id}"
    return f'{section}[{index}] ({what}, "{(item.description or "")[:60]}")'


def _merge_checks(section: str, old: list, new: list) -> tuple[list, list[CaseChange], list[str]]:
    pairs = _pair(old, new)
    merged: list = []
    changes: list[CaseChange] = []
    violations: list[str] = []
    for i, before in enumerate(old):
        if i not in pairs:
            violations.append(
                f"keep {_named(section, i, before)}: a revision may not remove it or change its target or check"
            )
            changes.append(CaseChange(section=section, status="removed", previous_index=i))
            continue
        after = new[pairs[i]]
        if _content(before) == _content(after):
            merged.append(before)
            continue
        if _value(before).strip() and not _value(after).strip():
            violations.append(f"keep a value in {_named(section, i, before)}: emptying it weakens the check")
        changes.append(CaseChange(section=section, status="changed", index=len(merged), previous_index=i))
        merged.append(after.model_copy(update={"basis": Basis.assumption}))
    for j, after in enumerate(new):
        if j not in pairs.values():
            changes.append(CaseChange(section=section, status="added", index=len(merged)))
            merged.append(after.model_copy(update={"basis": Basis.assumption}))
    return merged, changes, violations


def _step_key(step: TestStep) -> tuple:
    target = (step.target.inspection_id, step.target.finding_id) if step.target else None
    return (step.action, target, step.value if step.action in VALUE_ACTIONS else None)


def _merge_steps(old: list[TestStep], new: list[TestStep]) -> tuple[list[TestStep], list[CaseChange]]:
    merged: list[TestStep] = []
    changes: list[CaseChange] = []
    matcher = SequenceMatcher(a=[_step_key(s) for s in old], b=[_step_key(s) for s in new], autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            merged += old[i1:i2]
            continue
        for k in range(max(i2 - i1, j2 - j1)):
            i, j = i1 + k, j1 + k
            if j >= j2:
                changes.append(CaseChange(section="steps", status="removed", previous_index=i))
                continue
            status, previous = ("changed", i) if i < i2 else ("added", None)
            changes.append(CaseChange(section="steps", status=status, index=len(merged), previous_index=previous))
            step = new[j]
            merged.append(step if step.action in VALUE_ACTIONS else step.model_copy(update={"value": None}))
    return merged, changes


def merge(current: TestCase, proposed: TestCase) -> tuple[TestCase, list[CaseChange], list[str]]:
    """(the case accepting would save, what differs from `current`, the rules `proposed` breaks)."""
    preconditions, pre_changes, pre_violations = _merge_checks(
        "preconditions", current.preconditions, proposed.preconditions
    )
    steps, step_changes = _merge_steps(current.steps, proposed.steps)
    expected, exp_changes, exp_violations = _merge_checks("expected", current.expected, proposed.expected)
    violations = [*pre_violations, *exp_violations]
    case = current
    if not violations:
        case = current.model_copy(update={"preconditions": preconditions, "steps": steps, "expected": expected})
    return case, [*pre_changes, *step_changes, *exp_changes], violations


NO_CHANGE = (
    "the revised case is identical to current_case, but the tester asked for a change: apply latest_request "
    "(or set application_fault to true if it says the website is broken)"
)


def check_revision(current: TestCase, scope: LoopScope, plan_cases: list[TestCase] = ()):
    """The `check` hook for agent_loop.run: 5.1's rules, then the rules of a revision.

    A revision that changes nothing is sent back once: the tester asked for a change, unless the model
    judged the application at fault (then the case is copied unchanged on purpose). A second unchanged
    answer is kept: the case may already do what the comment asks, and the tester sees "changes nothing"."""
    asked_once = False

    def check(output: RevisionDraft) -> list[tuple[str | None, int | None, str]]:
        nonlocal asked_once
        problems = []
        for i, draft in enumerate(output.cases):
            nav = plan.Navigation.of([draft], scope, plan_cases)
            draft = plan.settle(draft, nav)
            found = plan.case_problems(draft, scope) + plan.left_page_problems(draft, nav)
            if not found:
                _, changes, found = merge(current, plan.to_case(draft, current.tc_id, scope))
                if not found and not changes and not output.application_fault and not asked_once:
                    asked_once = True
                    found = [NO_CHANGE]
            problems += [("cases", i, problem) for problem in found]
        return problems

    return check


def build_accept_edit(content: TestPlanContent, case: TestCase) -> EditPlanRequest:
    """The whole plan as a 5.2 edit, with `case` in place of the case of the same tc_id."""
    cases = [case if c.tc_id == case.tc_id else c for c in content.cases]
    return EditPlanRequest.model_validate({"cases": [c.model_dump(mode="json") for c in cases]})


# ---------------------------------------------------------------- open proposals, one per case


def proposals_path(tp_id: str) -> str:
    return f"artifacts/test_plan/{tp_id}/proposals.json"


def load_proposals(tp_id: str) -> list[PlanProposal]:
    if not store.exists(proposals_path(tp_id)):
        return []
    data = store.read_json(proposals_path(tp_id))
    return [PlanProposal.model_validate(p) for p in data.get("proposals", [])]


def save_proposal(proposal: PlanProposal) -> None:
    """Store an open proposal, replacing the case's earlier one."""

    def change(current: dict) -> dict:
        others = [p for p in current.get("proposals", []) if p["tc_id"] != proposal.tc_id]
        return {"proposals": [*others, proposal.model_dump(mode="json")]}

    store.update_json(proposals_path(proposal.tp_id), change, expected_rev=None)


def remove_proposal(tp_id: str, response_id: str) -> None:
    def change(current: dict) -> dict:
        return {"proposals": [p for p in current.get("proposals", []) if p["response_id"] != response_id]}

    store.update_json(proposals_path(tp_id), change, expected_rev=None)
