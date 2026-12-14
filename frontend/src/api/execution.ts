// Calls for /api/v1/execution (Epic 7). Approvals and starting a run answer directly; a run is a
// job: POST /runs -> {run_id, job_id} -> SSE /events/{job_id} -> job_done (the result is then
// read from /runs, which also says "running" after a reload).
import { apiGet, apiPost, apiUrl } from './client'
import type { Approval, ApproveRunRequest, Run, RunFeedback, RunStarted, StartRunRequest, VersionApprovals } from './types'

const versionQuery = (codeId: string, version: number) => `code_id=${encodeURIComponent(codeId)}&version=${version}`

export function getRunApprovals(codeId: string, version: number): Promise<VersionApprovals> {
  return apiGet<VersionApprovals>(`/execution/approvals?${versionQuery(codeId, version)}`)
}

/** G3: this exact version may be run. */
export function approveRun(body: ApproveRunRequest): Promise<Approval> {
  return apiPost<Approval>('/execution/approve', body)
}

/** G4: one more run of a version that has already run. */
export function approveRerun(body: ApproveRunRequest): Promise<Approval> {
  return apiPost<Approval>('/execution/approve-rerun', body)
}

export function startRun(body: StartRunRequest): Promise<RunStarted> {
  return apiPost<RunStarted>('/execution/runs', body)
}

/** One version's runs, oldest first. */
export function listRuns(codeId: string, version: number): Promise<Run[]> {
  return apiGet<Run[]>(`/execution/runs?${versionQuery(codeId, version)}`)
}

export function listFeedback(runId: string): Promise<RunFeedback[]> {
  return apiGet<RunFeedback[]>(`/execution/runs/${runId}/feedback`)
}

export function addFeedback(runId: string, tcId: string, text: string): Promise<RunFeedback> {
  return apiPost<RunFeedback>(`/execution/runs/${runId}/feedback`, { tc_id: tcId, text })
}

export const runEventsUrl = (jobId: string) => apiUrl(`/execution/events/${jobId}`)
export const screenshotUrl = (runId: string, tcId: string) => apiUrl(`/execution/runs/${runId}/cases/${tcId}/screenshot`)
export const traceUrl = (runId: string, tcId: string) => apiUrl(`/execution/runs/${runId}/cases/${tcId}/trace`)
