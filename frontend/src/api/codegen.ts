// Calls for /api/v1/codegen (Epic 6). Generate, validate, swap and approve answer directly;
// verify is a job: POST /code/{code_id}/verify -> {job_id} -> SSE /events/{job_id} -> job_done
// (which does not mean the check passed: re-read the validation records).
import { apiGet, apiPost, apiPut, apiUrl } from './client'
import type {
  Approval,
  ApproveCodeRequest,
  CodeValidation,
  SwapLocatorRequest,
  TestCodeVersion,
  ValidationRecord,
  VerifyJob,
} from './types'

/** The plan's code artifact at its latest version: a list of 0 or 1. */
export function listCode(tpId: string): Promise<TestCodeVersion[]> {
  return apiGet<TestCodeVersion[]>(`/codegen/code?tp_id=${encodeURIComponent(tpId)}`)
}

export function generateCode(tpId: string, version: number): Promise<TestCodeVersion> {
  return apiPost<TestCodeVersion>('/codegen/code', { tp_id: tpId, version })
}

export function getCode(codeId: string, version: number): Promise<TestCodeVersion> {
  return apiGet<TestCodeVersion>(`/codegen/code/${codeId}?version=${version}`)
}

export function getValidation(codeId: string, version: number): Promise<CodeValidation> {
  return apiGet<CodeValidation>(`/codegen/code/${codeId}/validation?version=${version}`)
}

export function validateCode(codeId: string, version: number): Promise<ValidationRecord> {
  return apiPost<ValidationRecord>(`/codegen/code/${codeId}/validate`, { version })
}

/** Every page by address, or (`currentPageOf`) one page's members on the browser's tab as it is. */
export function verifyCode(codeId: string, version: number, currentPageOf?: string): Promise<VerifyJob> {
  const body = currentPageOf ? { version, current_page_of: currentPageOf } : { version }
  return apiPost<VerifyJob>(`/codegen/code/${codeId}/verify`, body)
}

export const codeEventsUrl = (jobId: string) => apiUrl(`/codegen/events/${jobId}`)

/** `version` is the code version the tester reviewed (sent as If-Match). */
export function swapLocator(
  codeId: string,
  member: string,
  body: SwapLocatorRequest,
  version: number,
): Promise<TestCodeVersion> {
  return apiPut<TestCodeVersion>(`/codegen/code/${codeId}/members/${encodeURIComponent(member)}`, body, version)
}

export function approveCode(codeId: string, body: ApproveCodeRequest): Promise<Approval> {
  return apiPost<Approval>(`/codegen/code/${codeId}/approve`, body)
}
