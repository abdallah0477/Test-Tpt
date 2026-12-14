"""Shared helpers for writes that append a new version from the latest one (If-Match, AD-14).

A client sends `If-Match: <version>` with the version its edit was based on; a stale one is refused
with 409 `version_conflict` and `details.latest_version`, and nothing is stored.
"""

from app.utils.errors import ApiError


def parse_if_match(if_match: str | None, artifact: str, based_on: str = "read") -> int:
    """`If-Match: <version>` (quotes and W/ allowed): the version this write was based on.

    428 when missing, 400 when not a version number. `artifact` names it in messages ("code", "plan").
    """
    if if_match is None:
        raise ApiError(428, "if_match_required", f"send If-Match: <version> from the {artifact} version you {based_on}")
    raw = if_match.strip().removeprefix("W/").strip('"')
    if not raw.isdigit():
        raise ApiError(400, "invalid_if_match", f"If-Match must be the {artifact} version, e.g. If-Match: 3")
    return int(raw)


def version_conflict(message: str, latest_version: int) -> ApiError:
    return ApiError(409, "version_conflict", message, {"latest_version": latest_version})
