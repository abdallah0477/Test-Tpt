"""Prompts of v1/test_design, built with utils/prompting (AD-10).

Feature-written text (instructions, task) is trusted. The Findings in Scope, the goal,
the tester's clarification answers and the page URLs go into data blocks only.
"""

from contracts import Session, TestPlanContent

from app.utils import prompting
from app.utils.agent_loop import LoopScope
from app.v1.test_design import plan
from app.v1.test_design.schemas import MAX_CASES

INSTRUCTIONS = f"""Suggest between 1 and {MAX_CASES} test cases for the tester's Testing goal, using ONLY the \
Findings in the findings data (they are the tester's Scope). Each case in `cases` has:
- `title`: a short name; `text`: its purpose in one sentence; `refs`: every finding_id the case uses.
- `preconditions`: what must be true before the first step. Use `description`; add `finding_id` + `check` only \
when the page itself can show it (for example a field is visible). Write business or data state, such as an \
existing account or a logged-out user, as a description only.
- `steps`: actions in order. `action` is one of goto, click, fill, select, check, uncheck, press, hover. Every \
action except goto has a `finding_id`. fill only text fields and textareas, select only <select> elements, \
check only checkboxes and radios (choose a radio button with check), uncheck only checkboxes. fill and \
select need a `value`; press needs a key name such as Enter or Tab; goto's `value` is a URL.
- `expected`: what must be true after the steps, at least one per case. `check` is one of visible, hidden, \
enabled, disabled, checked, unchecked, text_contains, value_equals, attribute_equals, url_contains. Use \
`finding_id` when the result is an element in the findings data; when it is something not in the data (an \
error message, a success notice), leave `finding_id` null and say what it is in `description`. \
attribute_equals needs `attribute` and `value`; url_contains has no finding_id. \
Never use text_contains on an input, textarea or select (use value_equals or visible), and never let a \
precondition check the value a later step fills or selects into the same field (check visible instead).
Make expected results meaningful: they must check the behaviour the goal is about, not just that an element \
exists. Never invent finding_ids. Use the tester's answers in the history data as requirements."""


PAGES_INSTRUCTIONS = """
The Findings come from several pages of one workflow: `page` in each finding, and the pages data, say which. \
The test starts on page 1. Steps run in order, so act on a later page only after the steps that lead to it. \
A precondition with a check can only check an element of page 1."""


def _pages(scope: LoopScope) -> dict:
    """The page URL data block: one page, or the numbered list of several."""
    urls = [p.inspection.final_url or p.inspection.requested_url for p in scope.pages]
    if not scope.more:
        return {"page": {"url": urls[0]}}
    return {"pages": [{"page": n, "url": url} for n, url in enumerate(urls, start=1)]}


def history(session: Session) -> list[str]:
    """Earlier goals and answered clarification questions, oldest first."""
    lines = [f"earlier goal: {g.text}" for g in session.goals[:-1]]
    for turn in session.clarification:
        if turn.answer is not None:
            lines.append(f"asked: {turn.question} | tester answered: {turn.answer}")
        elif turn.skipped:
            lines.append(f"asked: {turn.question} | tester skipped")
    return lines


def plan_parts(session: Session, scope: LoopScope) -> prompting.PromptParts:
    return prompting.PromptParts(
        instructions=INSTRUCTIONS + (PAGES_INSTRUCTIONS if scope.more else ""),
        task="Suggest the test cases now as JSON.",
        inspection_id=scope.inspection.inspection_id,
        findings=list(scope.in_scope().values()),
        goal=session.current_goal,
        history=history(session),
        extra=_pages(scope),
        page_of=scope.page_numbers(),
    )


# ---------------------------------------------------------------- clarification (Story 5.3)
#
# The precedent to mirror is v1/assistant's _start_clarification / clarification_parts /
# clarification_check: one grounded question, a check hook enforcing exactly one question. The
# Findings are those of the plan's page Scopes plus every Finding the plan targets (Story 6.7).

PLAN_CLARIFICATION_INSTRUCTIONS = (
    "One item of the test plan is still an assumption: it has not been confirmed. Ask the tester exactly ONE "
    "specific question in `questions` to confirm or correct the targeted item described in the target_item "
    "data. Cite the FindingRef it is about in `refs` when target_item names one. Put grounded facts that "
    "motivate the question in `observed` (each citing refs), or leave it empty. Use only the findings data; "
    "never invent facts and never use outside knowledge of the site."
)


def plan_clarification_parts(
    item: plan.OpenAssumption, content: TestPlanContent, scope: LoopScope
) -> prompting.PromptParts:
    check = item.item.check
    target = item.item.target
    return prompting.PromptParts(
        instructions=PLAN_CLARIFICATION_INSTRUCTIONS,
        task="Ask your one clarification question now as JSON.",
        inspection_id=scope.inspection.inspection_id,
        findings=list(scope.in_scope().values()),
        goal=content.goal,
        page_of=scope.page_numbers(),
        extra={
            **(_pages(scope) if scope.more else {}),
            "target_item": {
                "tc_id": item.tc_id,
                "path": item.path,
                "description": item.item.description,
                "check": check.value if check else None,
                "attribute": item.item.attribute,
                "value": item.item.value,
                "finding_id": scope.model_id(target) if target else None,
            }
        },
    )


def plan_clarification_check(item: plan.OpenAssumption, scope: LoopScope):
    """Extra rules for the plan clarification answer: exactly one question, citing the targeted
    Finding (if any) in `refs`."""
    target_finding_id = scope.model_id(item.item.target) if item.item.target else None

    def check(output) -> list[tuple[str | None, int | None, str]]:
        problems: list[tuple[str | None, int | None, str]] = []
        if not output.questions:
            problems.append((None, None, "ask exactly one clarification question in `questions`"))
        for index in range(1, len(output.questions)):
            problems.append(("questions", index, "ask only one clarification question"))
        if output.questions and target_finding_id and target_finding_id not in output.questions[0].refs:
            problems.append(("questions", 0, f"cite the targeted Finding {target_finding_id} in refs"))
        return problems

    return check
