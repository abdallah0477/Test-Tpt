// Calls for /api/v1/test_design (Epic 5). Two job flows share one SSE route:
// generate: POST /plans {session_id} -> {job_id} -> SSE /events/{job_id} -> job_done.data.result_id (tp_id)
// clarify: POST /plans/{tp_id}/clarify -> {job_id} -> SSE /events/{job_id} -> job_done.data.result_id (response_id)
import { apiGet, apiPost, apiPut, apiUrl } from './client'
import type {
  ApprovePlanRequest,
  Approval,
  EditPlanRequest,
  PlanClarificationTurn,
  PlanJob,
  PlanProposal,
  TestPlanEditResult,
  TestPlanSummary,
  TestPlanVersion,
} from './types'

export function listPlans(sessionId: string): Promise<TestPlanSummary[]> {
  return apiGet<TestPlanSummary[]>(`/test_design/plans?session_id=${encodeURIComponent(sessionId)}`)
}

export function startPlan(sessionId: string): Promise<PlanJob> {
  return apiPost<PlanJob>('/test_design/plans', { session_id: sessionId })
}

export const planEventsUrl = (jobId: string) => apiUrl(`/test_design/events/${jobId}`)
/** Same SSE route as `planEventsUrl`; named separately so call sites read like the two jobs they follow. */
export const clarifyEventsUrl = planEventsUrl

export function getPlan(tpId: string, version?: number): Promise<TestPlanVersion> {
  const query = version === undefined ? '' : `?version=${version}`
  return apiGet<TestPlanVersion>(`/test_design/plans/${tpId}${query}`)
}

/** Whole-content replace; `version` is the plan version this edit was based on (sent as If-Match). */
export function editPlan(tpId: string, body: EditPlanRequest, version: number): Promise<TestPlanEditResult> {
  return apiPut<TestPlanEditResult>(`/test_design/plans/${tpId}`, body, version)
}

export function startClarify(tpId: string): Promise<PlanJob> {
  return apiPost<PlanJob>(`/test_design/plans/${tpId}/clarify`, {})
}

export function addPlanClarification(tpId: string, responseId: string): Promise<PlanClarificationTurn> {
  return apiPost<PlanClarificationTurn>(`/test_design/plans/${tpId}/clarification`, { response_id: responseId })
}

export function answerPlanClarification(tpId: string, clrId: string, text: string): Promise<TestPlanEditResult> {
  return apiPost<TestPlanEditResult>(`/test_design/plans/${tpId}/clarification/${clrId}/answer`, { text })
}

export function skipPlanClarification(tpId: string, clrId: string): Promise<PlanClarificationTurn> {
  return apiPost<PlanClarificationTurn>(`/test_design/plans/${tpId}/clarification/${clrId}/skip`, {})
}

export function listPlanClarification(tpId: string): Promise<PlanClarificationTurn[]> {
  return apiGet<PlanClarificationTurn[]>(`/test_design/plans/${tpId}/clarification`)
}

export function approvePlan(tpId: string, body: ApprovePlanRequest): Promise<Approval> {
  return apiPost<Approval>(`/test_design/plans/${tpId}/approve`, body)
}

/** Story 7.3: propose a revision of one test from the feedback given on it; a job like the others. */
export function reviseCase(tpId: string, runId: string, tcId: string): Promise<PlanJob> {
  return apiPost<PlanJob>(`/test_design/plans/${tpId}/revise`, { run_id: runId, tc_id: tcId })
}

export function listProposals(tpId: string): Promise<PlanProposal[]> {
  return apiGet<PlanProposal[]>(`/test_design/plans/${tpId}/proposals`)
}

/** `version` is the latest plan version the tester was looking at (sent as If-Match). */
export function acceptProposal(tpId: string, responseId: string, version: number): Promise<TestPlanEditResult> {
  return apiPost<TestPlanEditResult>(`/test_design/plans/${tpId}/proposals/${responseId}/accept`, {}, version)
}

export function discardProposal(tpId: string, responseId: string): Promise<PlanProposal> {
  return apiPost<PlanProposal>(`/test_design/plans/${tpId}/proposals/${responseId}/discard`, {})
}
