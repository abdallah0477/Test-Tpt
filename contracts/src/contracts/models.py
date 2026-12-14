"""Stored and boundary models shared by the backend and the Runner (AD-3).

Phase 1 models plus the version envelope (AD-5), and the Phase 2 content models
as they are built: TestPlanContent (Story 5.1), TestCodeContent (Story 6.1), RepairContent
(Story 8.2). RunResult is in runner_api.py (Story 7.1).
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
    turn survives later unrelated edits.

    `reason` says why the item was asked about: `assumption` (5.3, a model-phrased question about
    an unconfirmed item; the answer rewords `description`) or `not_renderable` (6.2, a code-built
    question about an untargeted visible/hidden check with no text; the answer becomes `value`).
    Turns stored before 6.2 have no `reason` and load as `assumption`."""

    clr_id: str
    tc_id: str = Field(pattern=r"^tc_\d+$")
    path: str = Field(pattern=r"^(preconditions|expected)\[\d+\]$")
    reason: Literal["assumption", "not_renderable"] = "assumption"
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
    pages: list[Scope] = Field(
        default_factory=list,
        description="One Scope per page of a multi-page plan, in order; the first is the start page (Story 6.7). "
        "Empty: `scope` alone is a one-page plan",
    )
    filters: ScopeFilters = Field(default_factory=ScopeFilters, description="Active group filters (FR-12)")
    confidence: float | None = Field(default=None, ge=0, le=1)
    actionable: bool = False
    clarification: list[ClarificationTurn] = Field(default_factory=list)

    @model_validator(mode="after")
    def _pages(self) -> "Session":
        ids = [p.inspection_id for p in self.pages]
        if None in ids or len(ids) != len(set(ids)):
            raise ValueError("pages holds one Scope per Inspection")
        return self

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
    """`content` of a test_plan version (AD-12). Every FindingRef points into one of `inspection_ids`:
    `inspection_id` (the start page) or `more_inspection_ids` (further pages, Story 6.7)."""

    __test__ = False  # not a pytest class

    inspection_id: str
    more_inspection_ids: list[str] = Field(
        default_factory=list,
        exclude_if=lambda v: not v,  # absent for one-page plans, so older stored versions keep their hashes
        description="The plan's further pages, in order (Story 6.7)",
    )
    goal: str | None = None
    cases: list[TestCase] = Field(min_length=1)

    @property
    def inspection_ids(self) -> list[str]:
        """Every page of the plan, the start page first."""
        return [self.inspection_id, *self.more_inspection_ids]

    @model_validator(mode="after")
    def _consistent(self) -> "TestPlanContent":
        ids = [c.tc_id for c in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("tc_id values must be unique")
        pages = self.inspection_ids
        if len(pages) != len(set(pages)):
            raise ValueError("a plan names each Inspection once")
        for case in self.cases:
            targets = [s.target for s in case.steps] + [x.target for x in [*case.preconditions, *case.expected]]
            for ref in targets:
                if ref is not None and ref.inspection_id not in pages:
                    raise ValueError(f"{case.tc_id} cites {ref.finding_id} of another Inspection")
            for item in case.preconditions:
                if item.target is not None and item.target.inspection_id != self.inspection_id:
                    raise ValueError(f"{case.tc_id}: a precondition can only check the start page")
        return self


# ---------------------------------------------------------------- feedback and revision (Story 7.3)


class RunFeedback(Model):
    """One line of runs/{run}/feedback.jsonl, appended by v1/execution: what the tester said about one test."""

    tc_id: str = Field(pattern=r"^tc_\d+$")
    text: str = Field(min_length=1)
    created_at: UtcDatetime = Field(default_factory=utc_now)


class CaseChange(Model):
    """One difference between a proposed case and the case it revises. `index` points into the proposed
    list, `previous_index` into the revised case's list (both from 0); an added item has no
    `previous_index`, a removed one no `index`. Only steps are ever removed."""

    section: Literal["preconditions", "steps", "expected"]
    status: Literal["changed", "added", "removed"]
    index: int | None = Field(default=None, ge=0)
    previous_index: int | None = Field(default=None, ge=0)


class PlanProposal(Model):
    """A proposed revision of one test case, stored beside the plan
    (artifacts/test_plan/{tp}/proposals.json, v1/test_design) until it is accepted or discarded."""

    tp_id: str
    tc_id: str = Field(pattern=r"^tc_\d+$")
    run_id: str
    response_id: str = Field(description="The model response behind it; also names the proposal")
    created_at: UtcDatetime = Field(default_factory=utc_now)
    base_version: int = Field(ge=1, description="The plan version whose case was revised")
    run_plan_version: int = Field(ge=1, description="The plan version the run's code was generated from")
    plan_moved: bool = Field(description="The plan changed since the run: the latest case was revised")
    application_warning: str | None = Field(
        default=None, description="Set when the failure looks like a fault in the application"
    )
    previous: TestCase
    case: TestCase = Field(description="The case as accepting would save it")
    changes: list[CaseChange] = Field(default_factory=list, description="Empty: the revision changes nothing")


# ---------------------------------------------------------------- test code (AD-12, Story 6.1)
#
# `content` of a test_code version. The .py files are always rendered from it
# (backend utils/code_render.render_code) and are never the source of truth. Cases keep
# the approved steps and checks, with each Finding target replaced by a member name.


class CodeStep(Model):
    """One approved step; `member` names a PageObject member (None only for goto)."""

    action: StepAction
    member: str | None = None
    value: str | None = None

    @model_validator(mode="after")
    def _shape(self) -> "CodeStep":
        if (self.action is StepAction.goto) == (self.member is not None):
            raise ValueError("goto has no member; every other action needs one")
        if self.action in VALUE_ACTIONS and self.value is None:
            raise ValueError(f"{self.action} needs a value")
        return self


class CodeCheck(Model):
    """One approved check (an expected result, or a precondition that has a check)."""

    member: str | None = None
    description: str | None = None
    check: CheckKind
    attribute: str | None = None
    value: str | None = None

    @model_validator(mode="after")
    def _shape(self) -> "CodeCheck":
        if self.check is CheckKind.url_contains and self.member is not None:
            raise ValueError("url_contains has no member")
        if self.member is None and self.check not in UNTARGETED_CHECKS:
            raise ValueError(f"{self.check} needs a member")
        if self.check in VALUE_CHECKS and self.value is None:
            raise ValueError(f"{self.check} needs a value")
        if (self.check is CheckKind.attribute_equals) != bool(self.attribute):
            raise ValueError("attribute is set exactly for attribute_equals")
        return self


class CodeCase(Model):
    """One approved test case as code. Free-text preconditions are kept as `notes`."""

    tc_id: str = Field(pattern=r"^tc_\d+$")
    test_name: str = Field(pattern=r"^test_[a-z0-9_]*$", max_length=40)
    title: str
    purpose: str = ""
    notes: list[str] = Field(default_factory=list, description="Free-text preconditions (not automated)")
    preconditions: list[CodeCheck] = Field(default_factory=list)
    steps: list[CodeStep] = Field(min_length=1)
    expected: list[CodeCheck] = Field(min_length=1)


class Member(Model):
    """A page-object member: the locator identity (strategy, args) and the Finding it locates."""

    name: str = Field(pattern=r"^[a-z_][a-z0-9_]*$", max_length=40)
    finding: FindingRef
    strategy: LocatorStrategy
    args: dict[str, LocatorArgValue]
    swapped: bool = Field(
        default=False,
        exclude_if=lambda v: not v,  # absent when false, so older stored versions keep their hashes
        description="The tester chose this locator (Story 6.5); regeneration keeps it",
    )

    @model_validator(mode="after")
    def _args(self) -> "Member":
        check_args(self.strategy.value, self.args)
        return self


class PageObject(Model):
    class_name: str = Field(pattern=r"^[A-Z][A-Za-z0-9]*$", max_length=40)
    module: str = Field(pattern=r"^[a-z_][a-z0-9_]*$", max_length=40)
    url: str
    members: list[Member] = Field(default_factory=list)
    inspection_id: str | None = Field(
        default=None,
        exclude_if=lambda v: v is None,  # absent for one-page code, so older stored versions keep their hashes
        description="The page's Inspection, set when the code has several pages (Story 6.8)",
    )

    @model_validator(mode="after")
    def _unique(self) -> "PageObject":
        names = [m.name for m in self.members]
        if len(names) != len(set(names)):
            raise ValueError("member names must be unique within a page object")
        return self


class TestCodeContent(Model):
    """`content` of a test_code version (AD-12). One PageObject per Inspection of the plan, the start
    page first; `inspection_id` is the start page's (Story 6.8)."""

    __test__ = False  # not a pytest class

    tp_id: str
    plan_version: int = Field(ge=1)
    inspection_id: str
    page_objects: list[PageObject] = Field(min_length=1)
    cases: list[CodeCase] = Field(min_length=1)

    def inspection_id_of(self, page: PageObject) -> str:
        return page.inspection_id or self.inspection_id

    @property
    def inspection_ids(self) -> list[str]:
        """Every page's Inspection, the start page first."""
        return [self.inspection_id_of(po) for po in self.page_objects]

    @model_validator(mode="after")
    def _pages(self) -> "TestCodeContent":
        pages = self.page_objects
        if len(pages) > 1 and any(po.inspection_id is None for po in pages):
            raise ValueError("every page object needs an inspection_id when there are several")
        if self.inspection_id_of(pages[0]) != self.inspection_id:
            raise ValueError("the first page object must be the start page")
        for name, values in (
            ("inspection_id", self.inspection_ids),
            ("class_name", [po.class_name for po in pages]),
            ("module", [po.module for po in pages]),
            ("member name", [m.name for po in pages for m in po.members]),
        ):
            if len(values) != len(set(values)):
                raise ValueError(f"{name} values must be unique across page objects")
        return self

    @model_validator(mode="after")
    def _consistent(self) -> "TestCodeContent":
        for name, values in (
            ("tc_id", [c.tc_id for c in self.cases]),
            ("test_name", [c.test_name for c in self.cases]),
        ):
            if len(values) != len(set(values)):
                raise ValueError(f"{name} values must be unique")
        members = {m.name for po in self.page_objects for m in po.members}
        for case in self.cases:
            for item in [*case.preconditions, *case.steps, *case.expected]:
                if item.member is not None and item.member not in members:
                    raise ValueError(f"{case.tc_id} uses unknown member {item.member!r}")
        for po in self.page_objects:
            for m in po.members:
                if m.finding.inspection_id != self.inspection_id_of(po):
                    raise ValueError(f"member {m.name} cites another Inspection")
        return self


class ValidationProblem(Model):
    """One finding of a code validation: where it is, which rule, and (for locators) which member."""

    file: str | None = Field(default=None, description="Rendered file path, e.g. pages/login_page.py")
    line: int | None = Field(default=None, ge=1)
    rule: str = Field(
        description="static: syntax | allowlist | locator | ruff_unavailable | a ruff code, e.g. F401; "
        "live: locator_live | unreachable | timeout | runner_error | gate | address | not_checked"
    )
    message: str
    member: str | None = None


class MemberCount(Model):
    """How many elements one member's locator matched on the live page."""

    member: str
    match_count: int = Field(ge=0)


class PageCheck(Model):
    """One page's latest live result for a code version (Story 6.8)."""

    inspection_id: str
    url: str = Field(description="The page's address, as the code knows it")
    mode: Literal["address", "current"] = Field(description="Loaded by address, or the tab the tester had open")
    passed: bool
    problems: list[ValidationProblem] = Field(default_factory=list)
    counts: list[MemberCount] | None = None
    final_url: str | None = None
    browser_ms: int | None = Field(default=None, ge=0)
    checked_at: UtcDatetime = Field(default_factory=utc_now)


class ValidationRecord(Model):
    """One line of artifacts/test_code/{code}/validation.jsonl, appended by v1/codegen (Stories 6.3, 6.4).

    `passed` is true only with zero problems. `counts`, `final_url`, `browser_ms` and `pages` belong to
    `live` records; they are null on `static` ones. A live record is cumulative: `pages` holds every
    checked page's latest result for this content hash, and an unchecked page is a problem.
    """

    code_id: str
    version: int = Field(ge=1)
    content_sha256: str
    kind: Literal["static", "live"]
    passed: bool
    problems: list[ValidationProblem] = Field(default_factory=list)
    checked_at: UtcDatetime = Field(default_factory=utc_now)
    counts: list[MemberCount] | None = None
    final_url: str | None = None
    browser_ms: int | None = Field(default=None, ge=0, description="Runner browser time; never model time")
    pages: list[PageCheck] | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description="Live records since Story 6.8: each checked page's latest result",
    )

    @model_validator(mode="after")
    def _passed(self) -> "ValidationRecord":
        if self.passed != (not self.problems):
            raise ValueError("passed must be true exactly when there are no problems")
        return self


# ---------------------------------------------------------------- repairs (Epic 8, Story 8.2)
#
# `content` of a repair version: what comparing one code version with new Inspections of its pages
# found. Only code fills it (v1/maintenance); scores come from one scoring function (AD-11).


class MemberStatus(StrEnum):
    unchanged = "unchanged"  # the member's locator still finds the matched element
    changed = "changed"  # one clear match, which needs another locator
    ambiguous = "ambiguous"  # the tester has to decide
    missing = "missing"  # nothing on the new page can be it


class RepairLocator(Model):
    """A locator identity (strategy, args); `expr` is display-only text."""

    strategy: LocatorStrategy
    args: dict[str, LocatorArgValue]
    expr: str = ""

    @model_validator(mode="after")
    def _render_expr(self) -> "RepairLocator":
        check_args(self.strategy.value, self.args)
        self.expr = render_locator(self)
        return self


class FieldDifference(Model):
    """One compared fingerprint field whose old and new values are not equal."""

    field: Literal["accessible_name", "label", "id", "data_testid", "name", "type", "container"]
    old: str | None = None
    new: str | None = None


class RepairCandidate(Model):
    """One element of the new page that could be the member's element."""

    finding: FindingRef
    score: float = Field(ge=0, le=1)
    differences: list[FieldDifference] = Field(default_factory=list)
    locator: LocatorCandidate | None = Field(default=None, description="Its best unique locator; null when none")


class RepairChoice(Model):
    """The element a member now points at, with the locator to use for it."""

    finding: FindingRef
    locator: RepairLocator


class RepairMember(Model):
    name: str
    page: str = Field(description="class_name of the member's page object")
    status: MemberStatus
    old_finding: FindingRef
    old_locator: RepairLocator
    candidates: list[RepairCandidate] = Field(default_factory=list, description="Highest score first")
    chosen: RepairChoice | None = None
    affected: list[str] = Field(default_factory=list, description="tc_id of every case that uses the member")

    @model_validator(mode="after")
    def _chosen(self) -> "RepairMember":
        if (self.chosen is not None) != (self.status in (MemberStatus.unchanged, MemberStatus.changed)):
            raise ValueError("chosen is set exactly for unchanged and changed members")
        return self


class RepairPage(Model):
    """One page object's Inspection and the new Inspection it was compared with."""

    class_name: str
    source_inspection_id: str
    inspection_id: str
    old_url: str
    new_url: str


class RepairFlag(Model):
    """A case whose `goto` or `url_contains` value refers to a page address that moved."""

    tc_id: str = Field(pattern=r"^tc_\d+$")
    kind: Literal["goto", "url_contains"]
    value: str
    old_url: str
    new_url: str


class RepairContent(Model):
    """`content` of a repair version."""

    code_id: str
    code_version: int = Field(ge=1)
    pages: list[RepairPage] = Field(min_length=1)
    members: list[RepairMember] = Field(default_factory=list)
    new_elements: list[FindingRef] = Field(
        default_factory=list, description="Elements of the new pages that are no member's candidate"
    )
    flags: list[RepairFlag] = Field(default_factory=list)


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
    mode: Literal["summary", "clarification", "suggestions", "test_plan", "plan_clarification", "plan_revision"] = (
        "summary"
    )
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
