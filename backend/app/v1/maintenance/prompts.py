"""Prompts of v1/maintenance, built with utils/prompting (AD-10).

Feature-written text (instructions, task) is trusted. The old element, the scored candidates and
their differences come from the page and from code (v1/maintenance/compare), and go into data
blocks only. Page 1 is always the old page and page 2 the new one.
"""

from contracts import MemberStatus, RepairMember

from app.utils import prompting
from app.utils.agent_loop import LoopScope

MAX_CANDIDATES = 5  # the highest-scored candidates shown to the model; the rest are counted, never hidden

INSTRUCTIONS = """A page of a web application changed. Code compared one element of a test's page object \
with every element of the same kind on the changed page, scored each one, and decided the member's status. \
You only EXPLAIN that evidence to a tester in a few short claims. You never decide anything: do not choose, \
recommend, reorder or rescore a candidate, and do not change or dispute the status.

The findings data holds elements of two pages:
- page 1 is the OLD page (before the change): the member's element as the test was written against it;
- page 2 is the NEW page (after the change): the scored candidates.
The member data names the member and the old element; the candidates data lists the candidates in the code's \
order with their score (0 to 1) and the compared fields that differ (old value -> new value).

Write:
- `observed`: facts the data shows, such as which fields of a candidate differ from the old element and how. \
Every observed claim cites, in `refs`, the finding_ids it is about: when it compares a candidate with the \
old element, cite both.
- `inferred`: at most two claims on what the differences mean for the tester (for example that a label was \
renamed, or that two candidates look alike, which is why the tester has to decide). Cite the finding_ids.
Cite only finding_ids from the findings data. Quote attribute values only exactly as they appear in the data \
(for example: label "Remember me"), or do not quote them. Keep each claim to one sentence."""

TASK = "Explain the evidence for this member now as JSON."

_REASONS = {
    MemberStatus.changed: "one clear best match, which needs another locator",
    MemberStatus.ambiguous: "no single clear match: the tester has to decide",
}


def _candidates(member: RepairMember, scope: LoopScope) -> list[dict]:
    shown = []
    for rank, candidate in enumerate(member.candidates[:MAX_CANDIDATES], start=1):
        item = {
            "rank": rank,
            "finding_id": scope.model_id(candidate.finding),
            "score": candidate.score,
            "differences": [d.model_dump(mode="json") for d in candidate.differences],
            "locator": candidate.locator.expr if candidate.locator else None,
        }
        if member.chosen is not None and member.chosen.finding == candidate.finding:
            item["chosen_by_code"] = True
        shown.append(item)
    return shown


def explain_parts(member: RepairMember, scope: LoopScope) -> prompting.PromptParts:
    new_page = scope.more[0].inspection
    pages = [
        {"page": 1, "is": "old", "url": scope.inspection.final_url or scope.inspection.requested_url},
        {"page": 2, "is": "new", "url": new_page.final_url or new_page.requested_url},
    ]
    data = {
        "name": member.name,
        "page_object": member.page,
        "old_element": scope.model_id(member.old_finding),
        "old_locator": member.old_locator.expr,
        "status": member.status.value,
        "status_means": _REASONS.get(member.status, ""),
    }
    hidden = len(member.candidates) - MAX_CANDIDATES
    if hidden > 0:
        data["lower_scored_candidates_not_shown"] = hidden
    return prompting.PromptParts(
        instructions=INSTRUCTIONS,
        task=TASK,
        inspection_id=scope.inspection.inspection_id,
        findings=list(scope.in_scope().values()),
        page_of=scope.page_numbers(),
        extra={"pages": pages, "member": data, "candidates": _candidates(member, scope)},
    )
