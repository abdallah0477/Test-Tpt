"""Average model response time per Session and per page (Story 9.3).

Computed on read from the Session's ModelCallRecords; never stored. Only fresh
calls (reused == false) count, every attempt is one call, and the mean is
model response time only (`response_ms`). Load time is its own mean, never
added in; browser, test and wait time are never mixed in.
"""

from contracts import Inspection, ModelCallRecord
from contracts.models import Model

from app.utils import context, store


class Avg(Model):
    inspection_id: str | None
    url: str | None
    calls: int  # fresh calls with a response time: the calls behind mean_ms
    mean_ms: float | None
    calls_without_time: int  # fresh calls with no response_ms, skipped
    reused_calls: int  # excluded, shown separately
    load_calls: int  # fresh calls with a load_ms: the calls behind mean_load_ms
    mean_load_ms: float | None


class Averages(Model):
    session: Avg
    pages: list[Avg]


def _mean(values: list[int]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def _url(inspection_id: str | None) -> str | None:
    if inspection_id is None or not store.exists(context.inspection_path(inspection_id)):
        return None
    inspection = Inspection.model_validate(store.read_json(context.inspection_path(inspection_id)))
    return inspection.final_url or inspection.requested_url


def _avg(records: list[ModelCallRecord], inspection_id: str | None, url: str | None) -> Avg:
    fresh = [r for r in records if not r.reused]
    timed = [r.response_ms for r in fresh if r.response_ms is not None]
    loads = [r.load_ms for r in fresh if r.load_ms is not None]
    return Avg(
        inspection_id=inspection_id,
        url=url,
        calls=len(timed),
        mean_ms=_mean(timed),
        calls_without_time=len(fresh) - len(timed),
        reused_calls=len(records) - len(fresh),
        load_calls=len(loads),
        mean_load_ms=_mean(loads),
    )


def averages(records: list[ModelCallRecord]) -> Averages:
    """Session average plus one entry per inspection_id, ordered by first call."""
    groups: dict[str | None, list[ModelCallRecord]] = {}
    for record in records:
        groups.setdefault(record.inspection_id, []).append(record)
    return Averages(
        session=_avg(records, None, None),
        pages=[_avg(rows, ins, _url(ins)) for ins, rows in groups.items()],
    )
