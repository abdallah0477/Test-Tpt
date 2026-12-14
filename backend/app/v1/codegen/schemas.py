"""Request/response models of v1/codegen (never stored as such; the stored shape is TestCodeContent)."""

from contracts import LocatorStrategy, TestCodeContent, ValidationRecord, VersionRef
from contracts.models import LocatorArgValue, Model, UtcDatetime
from pydantic import Field


class GenerateCodeRequest(Model):
    """Body of POST /code: the G1-approved plan version to generate code from."""

    tp_id: str
    version: int = Field(ge=1)


class CodeFile(Model):
    path: str = Field(description="Relative path in the job root, e.g. pages/login_page.py")
    text: str


class CodeWarning(Model):
    code: str = Field(description="e.g. no_unique_locator")
    member: str
    finding_id: str
    message: str


class TestCodeVersion(Model):
    """One stored version of a test_code artifact, with its rendered files and recomputed warnings."""

    __test__ = False  # not a pytest class

    code_id: str
    version: int
    versions: list[int] = Field(description="Every stored version number of this code artifact, oldest first")
    session_id: str
    created_at: UtcDatetime
    created_by: str
    derived_from: list[VersionRef]
    restored_from: int | None = None
    content_sha256: str
    content: TestCodeContent
    files: list[CodeFile] = Field(description="Rendered from content; never the source of truth")
    warnings: list[CodeWarning] = Field(default_factory=list, description="Recomputed on every read, not stored")
    changed: bool = Field(
        default=False,
        description="POST/PUT: false when the content equals the latest version (nothing written). GET: false",
    )
    approved: bool = Field(default=False, description="A G2 approval exists for exactly this version and hash")


class SwapLocatorRequest(Model):
    """Body of PUT /code/{code_id}/members/{member}: a stored candidate of that member's Finding."""

    strategy: LocatorStrategy
    args: dict[str, LocatorArgValue]


class ApproveCodeRequest(Model):
    """Body of POST /code/{code_id}/approve: the exact version the tester reviewed (G2)."""

    version: int = Field(ge=1)
    content_sha256: str


class ValidateCodeRequest(Model):
    """Body of POST /code/{code_id}/validate: the stored version to validate again."""

    version: int = Field(ge=1)


class VerifyCodeRequest(Model):
    """Body of POST /code/{code_id}/verify: the stored version to check on the live page."""

    version: int = Field(ge=1)
    current_page_of: str | None = Field(
        default=None,
        description="Count only this page's members (its inspection id), on the newest tab as it is (Story 6.8). "
        "Null: load every page's address in turn",
    )


class VerifyJob(Model):
    job_id: str = Field(description="Follow it on GET /api/v1/codegen/events/{job_id}")


class CodeValidation(Model):
    """GET /code/{code_id}/validation: the latest record of each kind for one version."""

    version: int
    static: ValidationRecord | None = Field(default=None, description="Latest static record, or null if none")
    live: ValidationRecord | None = Field(default=None, description="Latest live record, or null if none")
