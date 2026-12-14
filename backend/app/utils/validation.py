"""Reads of a code version's validation records (Stories 6.3, 6.4), shared by v1/codegen and
utils/gates. v1/codegen is still the only writer of validation.jsonl (AD-4)."""

from contracts import ValidationRecord

from app.utils import store


def validation_path(code_id: str) -> str:
    return f"artifacts/test_code/{code_id}/validation.jsonl"


def latest_record(code_id: str, version: int, kind: str = "static") -> ValidationRecord | None:
    """The last appended record of `kind` for `version`, or None."""
    found = None
    for line in store.read_jsonl(validation_path(code_id)):
        if line.get("version") == version and line.get("kind") == kind:
            found = line
    return None if found is None else ValidationRecord.model_validate(found)
