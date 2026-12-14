"""Request and response models of v1/execution (never stored)."""

from typing import Literal

from contracts import RunResult
from pydantic import BaseModel, ConfigDict, Field


class ApproveRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code_id: str
    version: int = Field(ge=1)
    content_sha256: str


class StartRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code_id: str
    version: int = Field(ge=1)
    reuse_login: bool = Field(
        default=False,
        description="Start every test signed in as in the Runner's browser (cookies and local storage); no trace",
    )
    tc_ids: list[str] | None = Field(
        default=None, description="Rerun only these tests; all when omitted. The first run is always all tests"
    )


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tc_id: str
    text: str = Field(min_length=1, max_length=1000, description="What the tester says about this test's result")


class VersionApprovals(BaseModel):
    """What the tester has approved for one code version, so a reload shows the same buttons."""

    approved: bool = Field(description="A G3 approval exists for exactly this version and hash")
    rerun_approved: bool = Field(description="A G4 approval is recorded and no run has used it yet")


class RunStarted(BaseModel):
    run_id: str
    job_id: str
    queue_position: int = 0


class Run(BaseModel):
    run_id: str
    code_id: str
    version: int
    state: Literal["running", "finished"]
    result: RunResult | None = Field(default=None, description="The stored run, once finished")
