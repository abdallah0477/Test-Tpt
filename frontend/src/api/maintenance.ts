// Calls for /api/v1/maintenance (Epic 8). A rescan compares one code version with new Inspections
// of its pages (made the usual way through /inspection first) and answers a repair version
// directly; answers and approve answer directly too; explanations are a job:
// POST /repairs/{rep_id}/explain -> {job_id} -> SSE /events/{job_id} -> job_done (re-read the repair).
import { apiGet, apiPost, apiUrl } from './client'
import type {
  ApproveRepairRequest,
  ExplainJob,
  RepairAnswerRequest,
  RepairApplied,
  RepairVersion,
  RescanRequest,
} from './types'

/** The code's repairs (one per compared code version), each at its latest version. */
export function listRepairs(codeId: string): Promise<RepairVersion[]> {
  return apiGet<RepairVersion[]>(`/maintenance/repairs?code_id=${encodeURIComponent(codeId)}`)
}

export function getRepair(repId: string, version?: number): Promise<RepairVersion> {
  return apiGet<RepairVersion>(`/maintenance/repairs/${repId}${version === undefined ? '' : `?version=${version}`}`)
}

export function compareRescans(body: RescanRequest): Promise<RepairVersion> {
  return apiPost<RepairVersion>('/maintenance/rescans', body)
}

/** `version` is the repair version the answer is based on (sent as If-Match). */
export function answerRepair(repId: string, body: RepairAnswerRequest, version: number): Promise<RepairVersion> {
  return apiPost<RepairVersion>(`/maintenance/repairs/${repId}/answers`, body, version)
}

/** G5 on exactly this repair version, then the new code version. */
export function approveRepair(repId: string, body: ApproveRepairRequest): Promise<RepairApplied> {
  return apiPost<RepairApplied>(`/maintenance/repairs/${repId}/approve`, body)
}

export function explainRepair(repId: string, member?: string): Promise<ExplainJob> {
  return apiPost<ExplainJob>(`/maintenance/repairs/${repId}/explain`, member ? { member } : {})
}

export const maintenanceEventsUrl = (jobId: string) => apiUrl(`/maintenance/events/${jobId}`)
