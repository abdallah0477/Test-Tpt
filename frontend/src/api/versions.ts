// Calls for /api/v1/versions (Epic 9): list an artifact's versions, diff two of them, restore one.
// `kind` is test_plan or test_code. Restore sends the latest version number as If-Match; a stale
// one is answered 409 version_conflict.
import { apiGet, apiPost } from './client'
import type { RestoreRequest, RestoreResult, VersionDiff, VersionKind, VersionList } from './types'

export const versionKeys = {
  list: (kind: VersionKind, id: string) => ['versions', kind, id] as const,
  diff: (kind: VersionKind, id: string, from: number, to: number) => ['versionDiff', kind, id, from, to] as const,
}

export function listVersions(kind: VersionKind, id: string): Promise<VersionList> {
  return apiGet<VersionList>(`/versions/${kind}/${id}`)
}

export function diffVersions(kind: VersionKind, id: string, from: number, to: number): Promise<VersionDiff> {
  return apiGet<VersionDiff>(`/versions/${kind}/${id}/diff?from=${from}&to=${to}`)
}

/** `latestVersion` is the latest version the tester saw (sent as If-Match). */
export function restoreVersion(
  kind: VersionKind,
  id: string,
  version: number,
  latestVersion: number,
): Promise<RestoreResult> {
  const body: RestoreRequest = { version }
  return apiPost<RestoreResult>(`/versions/${kind}/${id}/restore`, body, latestVersion)
}
