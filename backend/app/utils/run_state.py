"""The one test run that may be active (Story 7.1).

The Runner does one job at a time, so while a run is queued or running, inspect and verify
requests are refused instead of timing out behind it. In memory: the backend is one process
(AD-4), and execution's startup recovery reserves again for a run that is still going.
"""

from app.utils.errors import ApiError

_active: str | None = None


def active() -> str | None:
    return _active


def require_idle() -> None:
    """Raise 409 `run_in_progress` while a run is active."""
    if _active is not None:
        raise ApiError(
            409, "run_in_progress", "tests are running in the Runner; wait until the run ends", {"run_id": _active}
        )


def reserve(run_id: str) -> None:
    """Claim the Runner for a run; 409 when another run has it. Call without awaiting in between."""
    global _active
    require_idle()
    _active = run_id


def release(run_id: str) -> None:
    global _active
    if _active == run_id:
        _active = None


def reset() -> None:
    global _active
    _active = None
