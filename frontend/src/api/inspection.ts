// TanStack Query hooks and URL helpers for /api/v1/inspection.
import { useMutation, useQuery } from '@tanstack/react-query'
import { ApiRequestError, apiGet, apiPost, apiUrl } from './client'
import type { BlockedOrigins, Inspection, StartInspectionRequest, StartedJob } from './types'

export const inspectionKeys = {
  one: (inspectionId: string) => ['inspection', inspectionId] as const,
  current: (sessionId: string) => ['inspection', 'current', sessionId] as const,
  blocked: (sessionId: string) => ['inspection', 'blocked', sessionId] as const,
}

/** How often the blocked-site list is read: the tester navigates by hand, so nothing else tells the UI. */
const BLOCKED_POLL_MS = 2000

export function useInspection(inspectionId: string | null) {
  return useQuery({
    queryKey: inspectionKeys.one(inspectionId ?? ''),
    queryFn: () => apiGet<Inspection>(`/inspection/${inspectionId}`),
    enabled: inspectionId !== null,
    staleTime: Infinity, // a stored Inspection never changes
  })
}

/** The session's latest Inspection (null when it has none yet), to restore the view after a reload. */
export function useCurrentInspection(sessionId: string | null) {
  return useQuery({
    queryKey: inspectionKeys.current(sessionId ?? ''),
    queryFn: async (): Promise<Inspection | null> => {
      try {
        return await apiGet<Inspection>(`/inspection/current?session_id=${encodeURIComponent(sessionId ?? '')}`)
      } catch (error) {
        // 404 just means "no inspection yet" for a new session: not an error state.
        if (error instanceof ApiRequestError && error.status === 404) return null
        throw error
      }
    },
    enabled: sessionId !== null,
    // only the app's own inspection jobs move the view (they invalidate this query): a rescan made by
    // the Maintenance panel must not switch the workspace when the window regains focus (Story 8.6)
    refetchOnWindowFocus: false,
  })
}

export function startInspection(body: StartInspectionRequest): Promise<StartedJob> {
  return apiPost<StartedJob>('/inspection', body)
}

export function useRetryInspection() {
  return useMutation({
    mutationFn: (inspectionId: string) => apiPost<StartedJob>(`/inspection/${inspectionId}/retry`),
  })
}

export function useReinspect() {
  return useMutation({
    mutationFn: (sessionId: string) => apiPost<StartedJob>('/inspection/reinspect', { session_id: sessionId }),
  })
}

/** Inspect the Runner browser's newest tab as it is, without loading anything (Story 6.7). */
export function inspectCurrentPage(sessionId: string): Promise<StartedJob> {
  return apiPost<StartedJob>('/inspection/inspect-current', { session_id: sessionId })
}

export function useBlockedOrigins(sessionId: string | null) {
  return useQuery({
    queryKey: inspectionKeys.blocked(sessionId ?? ''),
    queryFn: () => apiGet<BlockedOrigins>(`/inspection/blocked?session_id=${encodeURIComponent(sessionId ?? '')}`),
    enabled: sessionId !== null,
    refetchInterval: BLOCKED_POLL_MS,
    retry: false,
  })
}

export function approveOrigin(sessionId: string, origin: string): Promise<BlockedOrigins> {
  return apiPost<BlockedOrigins>('/inspection/approve-origin', { session_id: sessionId, origin })
}

export const inspectionUrls = {
  screenshot: (inspectionId: string) => apiUrl(`/inspection/${inspectionId}/screenshot`),
  crop: (inspectionId: string, findingId: string) => apiUrl(`/inspection/${inspectionId}/crops/${findingId}`),
  export: (inspectionId: string) => apiUrl(`/inspection/${inspectionId}/export`),
  events: (jobId: string) => apiUrl(`/inspection/events/${jobId}`),
}
