"""Request/response models and the model-output schema of v1/test_design (never stored as such).

The stored shapes (TestPlanContent, TestCase, ...) live in contracts/. The model fills a
simpler draft: it cites Findings by finding_id and never sets `basis` or `tc_id`;
code adds those when the draft becomes plan content (plan.py).
"""

from contracts import CheckKind, StepAction, TestPlanContent, VersionRef
from contracts.models import Model, UtcDatetime
from pydantic import Field

from app.utils.agent_loop import Claim, FindingId

MAX_CASES = 2  # with every field required, 3 cases of a 13-field signup form hit the 1,536-token output cap


class PlanRequest(Model):
    session_id: str


class PlanJob(Model):
    job_id: str = Field(description="Stream /api/v1/test_design/events/{job_id}; job_done.data.result_id is the tp_id")
    confidence: float | None = None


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


class TestPlanSummary(Model):
    __test__ = False  # not a pytest class

    tp_id: str
    latest_version: int
    created_at: UtcDatetime = Field(description="When the latest version was written")
    inspection_id: str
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
