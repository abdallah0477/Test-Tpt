"""Assistant jobs on top of utils/jobs: the job id is the response_id, and the result is the stored response.

Steps: building_prompt -> calling_model -> validating -> retry_N -> ... -> done
(job_done, data.result_kind "response", data.result_id = response_id) or job_failed
(error.code model_unavailable | model_error | internal_error). No model tokens are streamed.
"""

from collections.abc import Awaitable, Callable

from contracts import DoneData

from app.utils import agent_loop
from app.utils import jobs as shared
from app.utils.jobs import Job, events, job, shutdown

__all__ = ["Job", "events", "job", "shutdown", "start"]

Runner = Callable[[Job], Awaitable[agent_loop.LoopResult]]


def start(session_id: str, runner: Runner) -> Job:
    async def run(job: Job) -> DoneData:
        result = await runner(job)
        return DoneData(result_kind="response", result_id=result.response.response_id)

    return shared.start(agent_loop.allocate_response_id(), session_id, run)
