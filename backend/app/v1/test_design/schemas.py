"""Request/response models and the model-output schema of v1/test_design (never stored as such).

The stored shapes (TestPlanContent, TestCase, ...) live in contracts/. The model fills a
simpler draft: it cites Findings by finding_id and never sets `basis` or `tc_id`;
code adds those when the draft becomes plan content (plan.py).
"""

from contracts import Basis, CheckKind, FindingRef, StepAction, TestPlanContent, TestStep, VersionRef
from contracts.models import Model, UtcDatetime
from pydantic import Field

from app.utils.agent_loop import Claim, FindingId

MAX_CASES = 2  # with every field required, 3 cases of a 13-field signup form hit the 1,536-token output cap


class PlanRequest(Model):
    session_id: str


class PlanJob(Model):
    job_id: str = Field(description="Stream /api/v1/test_design/events/{job_id}; job_done.data.result_id is the tp_id")
    confidence: float | None = None


class UnrenderableCheck(Model):
    """A check code can't turn into code without more detail (code_render.unrenderable)."""

    tc_id: str
    path: str = Field(description='e.g. "expected[0]"')


class TestPlanVersion(Model):
    """One stored version of a test plan (the version envelope with typed content)."""

    __test__ = False  # not a pytest class

    tp_id: str
    version: int
    versions: list[int] = Field(description="Every stored version number of this plan, oldest first")
    session_id: str
    created_at: UtcDatetime
    created_by: str
    derived_from: list[VersionRef]
    restored_from: int | None = None
    content_sha256: str
    content: TestPlanContent
    approved: bool = Field(description="A G1 approval exists for exactly this version and hash")
    unrenderable: list[UnrenderableCheck] = Field(description="Checks to clarify before code can be generated")


class TestPlanEditResult(TestPlanVersion):
    """Response of PUT /plans/{tp_id}: the stored version plus whether a new one was written."""

    __test__ = False  # not a pytest class

    changed: bool = Field(description="False when the edit matched vN byte-for-byte: vN is returned, nothing written")


class TestPlanSummary(Model):
    __test__ = False  # not a pytest class

    tp_id: str
    latest_version: int
    created_at: UtcDatetime = Field(description="When the latest version was written")
    inspection_id: str
    more_inspection_ids: list[str] = Field(
        default_factory=list,
        exclude_if=lambda v: not v,
        description="The plan's further pages (Story 6.7); absent for a one-page plan",
    )
    goal: str | None = None
    case_count: int
    assumption_count: int = Field(description="Preconditions and expected results still labelled assumption")


# ---------------------------------------------------------------- model output schema
#
# Every field is required (nullable where it may be empty). Ollama's schema-constrained output
# lets the model skip optional fields, and qwen3:4b did: with defaults it left out `expected`,
# `preconditions` and the description of untargeted checks (live run, 2026-12-09).


class DraftStep(Model):
    action: StepAction
    finding_id: FindingId | None = Field(description="The Finding acted on; null only for goto")
    value: str | None = Field(
        description="Text to fill, option to select, key name to press (e.g. Enter), URL to open; else null"
    )


class DraftCheck(Model):
    description: str = Field(description="What is checked, in words, e.g. 'error message under Email'")
    finding_id: FindingId | None = Field(description="The Finding checked, or null if it is not in the findings")
    check: CheckKind
    attribute: str | None = Field(description="Attribute name for attribute_equals, else null")
    value: str | None = Field(description="Expected text, value or URL part; null for state checks")


class DraftPrecondition(Model):
    description: str = Field(description="What must be true before the first step")
    finding_id: FindingId | None = Field(description="Only with a check that verifies it on the page, else null")
    check: CheckKind | None
    attribute: str | None
    value: str | None


class DraftCase(Claim):
    """A suggested test case. `text` is its purpose; `refs` are every finding_id it uses."""

    text: str = Field(description="Purpose of the test case in one sentence")
    title: str
    preconditions: list[DraftPrecondition]
    steps: list[DraftStep] = Field(min_length=1)
    expected: list[DraftCheck] = Field(min_length=1)


class PlanDraft(Model):
    cases: list[DraftCase] = Field(min_length=1, max_length=MAX_CASES)


class RevisionDraft(Model):
    """A proposed revision of one case (Story 7.3). The judgement comes first so it is made before the draft."""

    application_fault: bool = Field(description="True when the application, not the test, is wrong")
    fault_reason: str | None = Field(description="One sentence saying why the application is wrong, else null")
    cases: list[DraftCase] = Field(min_length=1, max_length=1)


class ReviseRequest(Model):
    """Body of POST /plans/{tp_id}/revise: the run and test whose feedback the revision answers."""

    run_id: str
    tc_id: str


# ---------------------------------------------------------------- edit request schema (Story 5.2)
#
# Backend-only: never stored as such and never part of contracts/. `basis` accepts the full
# Basis enum here (so a client's `observed` claim parses); whether that claim is allowed is a
# validation-layer rule (plan.py), not a schema rule -- `observed` is always code-recomputed.


class EditPrecondition(Model):
    target: FindingRef | None = None
    description: str | None = None
    check: CheckKind | None = None
    attribute: str | None = None
    value: str | None = None
    basis: Basis = Basis.assumption


class EditExpected(EditPrecondition):
    """Same shape as EditPrecondition; ExpectedResult's `check` is required, enforced on build."""


class EditTestCase(Model):
    tc_id: str | None = Field(
        default=None, pattern=r"^tc_\d+$", description="Cite an id from vN to keep it; omit for a new case"
    )
    title: str = ""
    purpose: str = ""
    preconditions: list[EditPrecondition] = Field(default_factory=list)
    steps: list[TestStep] = Field(default_factory=list)
    expected: list[EditExpected] = Field(default_factory=list)


class EditPlanRequest(Model):
    """Body of PUT /plans/{tp_id}: the whole edited plan content, replacing vN's cases."""

    cases: list[EditTestCase] = Field(min_length=1)


# ---------------------------------------------------------------- clarification (Story 5.3)
#
# One assumption clarified per /clarify call; code (plan.py) picks it, never the client or
# the model. The model only phrases the question, reusing utils/agent_loop the same way
# v1/assistant's clarification does, but scoped to the whole Inspection (AD-11 widened rule).


class PlanQuestion(Claim):
    """A clarification question about one targeted assumption of a test plan."""


class PlanClarificationOutput(Model):
    observed: list[Claim] = Field(default_factory=list, description="Grounded facts that motivate the question")
    questions: list[PlanQuestion] = Field(default_factory=list, description="Exactly one question about the item")


class ClarifyResponseRequest(Model):
    """Body of POST /plans/{tp_id}/clarification: store the question of a validated response as a new turn."""

    response_id: str


class ClarificationAnswerRequest(Model):
    text: str = Field(min_length=1, max_length=2000)


# ---------------------------------------------------------------- approval (Story 5.4)


class ApprovePlanRequest(Model):
    """Body of POST /plans/{tp_id}/approve: the exact version and hash the tester reviewed."""

    version: int = Field(ge=1)
    content_sha256: str
