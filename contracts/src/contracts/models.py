"""Stored and boundary models shared by the backend and the Runner (AD-3).

Phase 1 models plus the version envelope (AD-5), and the Phase 2 content models
as they are built: TestPlanContent (Story 5.1). TestCode, Repair and RunResult follow.
"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from contracts.ids import utc_now
from contracts.locators import check_args, render_locator


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware (UTC)")
    return value.astimezone(UTC)


UtcDatetime = Annotated[datetime, AfterValidator(_as_utc)]
"""ISO-8601 UTC timestamp; serialized with a trailing `Z`."""


class Model(BaseModel):
    """Base for every contract model: unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- enums


class InspectionStatus(StrEnum):
    complete = "complete"
    partial = "partial"
    unreachable = "unreachable"
    timeout = "timeout"
    login_required = "login_required"


class Visibility(StrEnum):
    visible = "visible"
    hidden = "hidden"
    inaccessible = "inaccessible"


class LocatorStrategy(StrEnum):
    role = "role"
    label = "label"
    test_id = "test_id"
    css = "css"
    text = "text"


class Reliability(StrEnum):
    High = "High"
    Medium = "Medium"
    Low = "Low"


class Gate(StrEnum):
    G0 = "G0"  # target origin approved
    G1 = "G1"  # test plan approved
    G2 = "G2"  # generated code reviewed
    G3 = "G3"  # execution approved
    G4 = "G4"  # rerun approved
    G5 = "G5"  # maintenance repair approved


class ValidationOutcome(StrEnum):
    passed = "passed"
    failed_retried = "failed_retried"
    blocked = "blocked"


# ---------------------------------------------------------------- findings


class FindingRef(Model):
    """The only way to point at a Finding from outside its Inspection (AD-11)."""

    inspection_id: str
    finding_id: str = Field(pattern=r"^f_\d{3,}$")


class BBox(Model):
    x: float
    y: float
    width: float
    height: float


class Fingerprint(Model):
    """Matching inputs produced by the Runner (AD-11)."""

    role: str | None = None
    accessible_name: str | None = None
    tag: str
    type: str | None = None
    container: str | None = None
    id: str | None = None
    name: str | None = None
    data_testid: str | None = None
    label: str | None = None


LocatorArgValue = str | bool


class LocatorCandidate(Model):
    """A locator identified by (strategy, args); `expr` is display-only text."""

    strategy: LocatorStrategy
    args: dict[str, LocatorArgValue]
    expr: str = ""
    match_count: int = Field(ge=0)
    rank: int = Field(ge=1)
    reliability: Reliability

    @model_validator(mode="after")
    def _render_expr(self) -> "LocatorCandidate":
        check_args(self.strategy.value, self.args)
        self.expr = render_locator(self)
        return self

    def identity(self) -> tuple[str, tuple[tuple[str, LocatorArgValue], ...]]:
        return (self.strategy.value, tuple(sorted(self.args.items())))


class Finding(Model):
    finding_id: str = Field(pattern=r"^f_\d{3,}$")
    tag: str
    type: str | None = None
    role: str | None = None
    accessible_name: str | None = None
    label: str | None = None
    visible_text: str | None = None
    attributes: dict[str, str] = Field(
        default_factory=dict, description="DOM attributes exactly as observed (boolean attributes have value '')"
    )
    visibility: Visibility
    bbox: BBox | None = None
    container: str | None = Field(default=None, description="Containing landmark or form, e.g. form#login")
    fingerprint: Fingerprint
    locators: list[LocatorCandidate] = Field(default_factory=list)
    dom_snippet: str | None = None
    crop: str | None = Field(default=None, description="Crop image path relative to data/")


class InspectionCounts(Model):
    total: int = 0
    visible: int = 0
    hidden: int = 0
    inaccessible: int = 0


class Inspection(Model):
    inspection_id: str
    session_id: str
    requested_url: str
    final_url: str | None = None
    captured_at: UtcDatetime
    status: InspectionStatus
    reason: str | None = Field(default=None, description="Why the status is not complete, with possible causes")
    screenshot: str | None = Field(default=None, description="Screenshot path relative to data/")
    counts: InspectionCounts = Field(default_factory=InspectionCounts)
    browser_ms: int | None = None
    findings: list[Finding] = Field(default_factory=list)


# ---------------------------------------------------------------- session


class GoalEntry(Model):
    text: str
    set_at: UtcDatetime = Field(default_factory=utc_now)


class Scope(Model):
    """A Scope is bound to exactly one Inspection (AD-11)."""

    inspection_id: str | None = None
    refs: list[FindingRef] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_inspection(self) -> "Scope":
        for ref in self.refs:
            if ref.inspection_id != self.inspection_id:
                raise ValueError("every FindingRef in a Scope must belong to the Scope's inspection")
        return self


class ScopeFilters(Model):
    """Group filters (FR-12), stored in Session.filters. Combined with AND; empty lists don't filter.

    Semantics are implemented by backend utils/scope_filter.apply_filters() and mirrored in the UI.
    """

    container: str | None = Field(default=None, description="Exact Finding.container, e.g. form#login")
    element_types: list[str] = Field(default_factory=list, description="Match Finding.tag or Finding.type")
    include_hidden: bool = Field(default=True, description="False keeps only visible Findings")
    only_clickable: bool = False
    roles: list[str] = Field(default_factory=list, description="Match Finding.role")
    exclude_types: list[str] = Field(default_factory=list, description="Drop Findings whose tag or type is listed")
    exclude_roles: list[str] = Field(default_factory=list)


class ClarificationTurn(Model):
    clr_id: str
    question: str
    refs: list[FindingRef] = Field(default_factory=list)
    answer: str | None = None
    skipped: bool = False
    asked_at: UtcDatetime = Field(default_factory=utc_now)
    answered_at: UtcDatetime | None = None


class PlanClarificationTurn(Model):
    """One turn of a test plan's clarification flow (Story 5.3), stored in
    artifacts/test_plan/{tp_id}/clarification.json. Keyed by {tc_id, path} (the same addressing
    5.2's edit problems use, e.g. "preconditions[0]", "expected[2]"), not by plan version, so a
    turn survives later unrelated edits."""

    clr_id: str
    tc_id: str = Field(pattern=r"^tc_\d+$")
    path: str = Field(pattern=r"^(preconditions|expected)\[\d+\]$")
    target: FindingRef | None = None
    question: str
    answer: str | None = None
    skipped: bool = False
    asked_at: UtcDatetime = Field(default_factory=utc_now)
    answered_at: UtcDatetime | None = None


class Session(Model):
    """Stored in sessions/{ses}/session.json, owned by v1/session (AD-20)."""

    session_id: str
    rev: int = 0
    created_at: UtcDatetime = Field(default_factory=utc_now)
    updated_at: UtcDatetime = Field(default_factory=utc_now)
    inspection_ids: list[str] = Field(default_factory=list)
    goals: list[GoalEntry] = Field(default_factory=list, description="Goal history; the last entry is current")
    scope: Scope = Field(default_factory=Scope)
    filters: ScopeFilters = Field(default_factory=ScopeFilters, description="Active group filters (FR-12)")
    confidence: float | None = Field(default=None, ge=0, le=1)
    actionable: bool = False
    clarification: list[ClarificationTurn] = Field(default_factory=list)

    @property
    def current_goal(self) -> str | None:
        return self.goals[-1].text if self.goals else None


# ---------------------------------------------------------------- approvals & versions


class VersionRef(Model):
    kind: str
    id: str
    version: int = Field(ge=1)


class OriginTarget(Model):
    origin: str


class Approval(Model):
    """One line of sessions/{ses}/approvals.jsonl, written only by gates.record() (AD-6)."""

    gate: Gate
    session_id: str
    target: VersionRef | OriginTarget
    content_sha256: str | None = None
    approved_at: UtcDatetime = Field(default_factory=utc_now)


class VersionEnvelope(Model):
    """artifacts/{kind}/{id}/v{n}.json; `version` and `content_sha256` come from store (AD-5)."""

    kind: str
    id: str
    version: int = Field(ge=1)
    session_id: str
    created_at: UtcDatetime
    created_by: str
    derived_from: list[VersionRef] = Field(default_factory=list)
    restored_from: int | None = None
    content_sha256: str
    content: dict[str, Any]


# ---------------------------------------------------------------- test plans (AD-12, Story 5.1)


class StepAction(StrEnum):
    """Each action maps to one Playwright call when code is rendered (Epic 6)."""

    goto = "goto"
    click = "click"
    fill = "fill"
    select = "select"
    check = "check"
    uncheck = "uncheck"
    press = "press"
    hover = "hover"


class CheckKind(StrEnum):
    """Each check maps to one Playwright assertion when code is rendered (Epic 6)."""

    visible = "visible"
    hidden = "hidden"
    enabled = "enabled"
    disabled = "disabled"
    checked = "checked"
    unchecked = "unchecked"
    text_contains = "text_contains"
    value_equals = "value_equals"
    attribute_equals = "attribute_equals"
    url_contains = "url_contains"


class Basis(StrEnum):
    """Where an expected result or precondition comes from. Set by code, never by the model."""

    observed = "observed"  # the Inspection already shows it to be true
    tester_confirmed = "tester_confirmed"  # the tester confirmed it (Stories 5.2, 5.3)
    assumption = "assumption"  # nobody has shown it yet; blocks G1 (Story 5.4)


VALUE_ACTIONS = (StepAction.goto, StepAction.fill, StepAction.select, StepAction.press)
UNTARGETED_CHECKS = (CheckKind.visible, CheckKind.hidden, CheckKind.text_contains, CheckKind.url_contains)
VALUE_CHECKS = (CheckKind.text_contains, CheckKind.value_equals, CheckKind.attribute_equals, CheckKind.url_contains)


class TestStep(Model):
    """One action. `goto` has no target and its value is the URL; every other action targets a Finding."""

    __test__ = False  # not a pytest class

    action: StepAction
    target: FindingRef | None = None
    value: str | None = Field(default=None, description="Text to fill, option to select, key to press, or URL")

    @model_validator(mode="after")
    def _shape(self) -> "TestStep":
        if self.action is StepAction.goto:
            if self.target is not None:
                raise ValueError("goto has no target")
        elif self.target is None:
            raise ValueError(f"{self.action} needs a target Finding")
        if self.action in VALUE_ACTIONS and self.value is None:
            raise ValueError(f"{self.action} needs a value")
        return self


class _Check(Model):
    """A check on a Finding (`target`) or, without a target, on something described in words."""

    target: FindingRef | None = None
    description: str | None = Field(default=None, description="What is checked, e.g. 'error message'")
    check: CheckKind | None = None
    attribute: str | None = Field(default=None, description="Attribute name for attribute_equals")
    value: str | None = None
    basis: Basis = Basis.assumption

    @model_validator(mode="after")
    def _shape(self) -> "_Check":
        if self.check is None:
            if self.target is not None:
                raise ValueError("a target needs a check")
        else:
            if self.check is CheckKind.url_contains and self.target is not None:
                raise ValueError("url_contains has no target")
            if self.target is None and self.check not in UNTARGETED_CHECKS:
                raise ValueError(f"{self.check} needs a target Finding")
            if self.check in VALUE_CHECKS and self.value is None:
                raise ValueError(f"{self.check} needs a value")
            if (self.check is CheckKind.attribute_equals) != bool(self.attribute):
                raise ValueError("attribute is set exactly for attribute_equals")
        if self.target is None and self.check is not CheckKind.url_contains and not (self.description or "").strip():
            raise ValueError("a check without a target needs a description")
        return self


class Precondition(_Check):
    """What must hold before step 1. Without a check it is free text, so it can only be an assumption."""


class ExpectedResult(_Check):
    """What must hold after the steps. A check is required."""

    @model_validator(mode="after")
    def _needs_check(self) -> "ExpectedResult":
        if self.check is None:
            raise ValueError("an expected result needs a check")
        return self


class TestCase(Model):
    """One test case. No status field: review is editing + G1, and run results live in runs/ (Epic 7)."""

    __test__ = False  # not a pytest class

    tc_id: str = Field(pattern=r"^tc_\d+$", description="Unique within the plan, assigned by code: tc_1, tc_2, ...")
    title: str = Field(min_length=1)
    purpose: str = ""
    preconditions: list[Precondition] = Field(default_factory=list)
    steps: list[TestStep] = Field(min_length=1)
    expected: list[ExpectedResult] = Field(min_length=1)


class TestPlanContent(Model):
    """`content` of a test_plan version (AD-12). Every FindingRef points into `inspection_id`."""

    __test__ = False  # not a pytest class

    inspection_id: str
    goal: str | None = None
    cases: list[TestCase] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> "TestPlanContent":
        ids = [c.tc_id for c in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("tc_id values must be unique")
        for case in self.cases:
            targets = [s.target for s in case.steps] + [x.target for x in [*case.preconditions, *case.expected]]
            for ref in targets:
                if ref is not None and ref.inspection_id != self.inspection_id:
                    raise ValueError(f"{case.tc_id} cites {ref.finding_id} of another Inspection")
        return self


# ---------------------------------------------------------------- model usage & assistant


class ModelCallRecord(Model):
    """One line of usage/model_calls.jsonl per attempt (AD-9)."""

    call_id: str
    session_id: str
    inspection_id: str | None = None
    feature: str
    response_id: str | None = None
    attempt: int = Field(ge=1)
    role: Literal["assistant", "codegen"]
    provider: Literal["ollama", "cloud"]
    model: str
    setup: str = Field(description="Hardware / runtime or API setup, e.g. 'RTX 3060 6GB, Ollama 0.40.16'")
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    tokens_source: Literal["runtime", "estimate"]
    load_ms: int | None = None
    wait_ms: int | None = None
    response_ms: int | None = None
    started_at: UtcDatetime
    validation_outcome: ValidationOutcome
    reused: bool = False


class ResponseItem(Model):
    text: str
    refs: list[FindingRef] = Field(default_factory=list)


class ResponseSections(Model):
    """Empty sections are omitted in the UI (FR-15)."""

    observed: list[ResponseItem] = Field(default_factory=list)
    inferred: list[ResponseItem] = Field(default_factory=list)
    unverified: list[ResponseItem] = Field(default_factory=list)
    next_step: list[ResponseItem] = Field(default_factory=list)


class ResponseValidation(Model):
    outcome: ValidationOutcome
    retries: int = Field(default=0, ge=0)
    errors: list[str] = Field(default_factory=list)
    blocked_count: int = Field(default=0, ge=0)


class AssistantResponse(Model):
    """sessions/{ses}/responses/{resp}.json, written once by utils/agent_loop."""

    response_id: str
    session_id: str
    inspection_id: str | None = None
    feature: str
    created_at: UtcDatetime = Field(default_factory=utc_now)
    mode: Literal["summary", "clarification", "suggestions", "test_plan", "plan_clarification"] = "summary"
    sections: ResponseSections = Field(default_factory=ResponseSections)
    validation: ResponseValidation
    withheld_notice: str | None = Field(default=None, description="Shown when claims were blocked")
    call_ids: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- errors


class ErrorBody(Model):
    code: str
    message: str
    details: dict[str, Any] | None = None


class ErrorEnvelope(Model):
    """Every API error response: {"error": {code, message, details}} (AD-14)."""

    error: ErrorBody
