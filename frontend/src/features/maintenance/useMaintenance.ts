// State and actions of the Maintenance panel (Story 8.6).
//
// useRescan: a new Inspection of every page of the latest code version, without opening it (the
// workspace keeps showing the plan and code being repaired): the start page by address, each further
// page from the live browser's tab once the tester got there by hand; then the comparison.
// useRepair: the code's latest repair (it survives a reload), answers, explanations and G5 approval.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { apiGet, errorCode, errorMessage } from '../../api/client'
import { inspectCurrentPage, inspectionKeys, inspectionUrls, startInspection } from '../../api/inspection'
import {
  answerRepair,
  approveRepair,
  compareRescans,
  explainRepair,
  listRepairs,
  maintenanceEventsUrl,
} from '../../api/maintenance'
import type {
  DoneData,
  FindingRef,
  Inspection,
  RepairApplied,
  RepairVersion,
  StartedJob,
  TestCodeVersion,
} from '../../api/types'
import { usageKeys, useSessionUsage } from '../../api/usage'
import { useJobEvents } from '../../api/useJobEvents'
import { currentRepair } from './repairText'

export const repairKeys = { list: (codeId: string) => ['repairs', codeId] as const }

const FINISHED = ['done', 'failed', 'closed']

/** One page of the code: its Inspection and address before the rescan. */
export interface CodePage {
  sourceId: string
  className: string
  url: string
}

export function codePages(code: TestCodeVersion): CodePage[] {
  return code.content.page_objects.map((page) => ({
    sourceId: page.inspection_id ?? code.content.inspection_id,
    className: page.class_name,
    url: page.url,
  }))
}

/** Replaces (or adds) one repair in the cached list. */
function withRepair(list: RepairVersion[] | undefined, repair: RepairVersion): RepairVersion[] {
  const rest = (list ?? []).filter((r) => r.repair_id !== repair.repair_id)
  return [...rest, repair]
}

// ---------------------------------------------------------------- rescan and compare

export function useRescan(code: TestCodeVersion, onCompared: (repair: RepairVersion) => void) {
  const queryClient = useQueryClient()
  const pages = codePages(code)
  const [startUrl, setStartUrl] = useState(pages[0].url)
  const [rescans, setRescans] = useState<Record<string, string>>({}) // source Inspection -> new one
  const [job, setJob] = useState<{ jobId: string; sourceId: string } | null>(null)
  const [error, setError] = useState<string | null>(null)

  const pageNumber = (sourceId: string) => pages.findIndex((p) => p.sourceId === sourceId) + 1

  /** Keeps a finished rescan only when it is complete; anything else is a message, nothing changes. */
  async function finished(sourceId: string, inspectionId: string, status: string | null | undefined) {
    let reason: string | null = null
    if (status !== 'complete') {
      const inspection = await queryClient
        .fetchQuery({
          queryKey: inspectionKeys.one(inspectionId),
          queryFn: () => apiGet<Inspection>(`/inspection/${inspectionId}`),
          staleTime: Infinity,
        })
        .catch(() => null)
      if (inspection?.status === 'complete') status = 'complete'
      else {
        status = inspection?.status ?? status ?? 'unknown'
        reason = inspection?.reason ?? null
      }
    }
    if (status === 'complete') {
      setRescans((r) => ({ ...r, [sourceId]: inspectionId }))
      return
    }
    setError(
      `Page ${pageNumber(sourceId)} could not be rescanned (${status})${reason ? `: ${reason}` : ''}. ` +
        'Nothing was compared; the earlier repair is unchanged.',
    )
  }

  const events = useJobEvents(job?.jobId ?? null, inspectionUrls.events, {
    onDone: (data: DoneData) => {
      if (!job) return
      if (data.result_kind === 'inspection') void finished(job.sourceId, data.result_id, data.inspection_status)
    },
    onFailed: (failure) => setError(`${failure.message} (${failure.code})`),
  })

  const start = useMutation({
    mutationFn: ({ sourceId }: { sourceId: string }) =>
      sourceId === pages[0].sourceId
        ? startInspection({ session_id: code.session_id, url: startUrl.trim() })
        : inspectCurrentPage(code.session_id),
    onMutate: () => {
      setError(null)
      setJob(null)
    },
    onSuccess: (started: StartedJob, { sourceId }) => {
      // stored without a job (e.g. the Runner is unreachable): its status says what happened
      if (started.inspection_status) void finished(sourceId, started.inspection_id, started.inspection_status)
      else setJob({ jobId: started.job_id, sourceId })
    },
    onError: (e) => setError(errorMessage(e)),
  })

  const compare = useMutation({
    mutationFn: () =>
      compareRescans({
        code_id: code.code_id,
        version: code.version,
        pages: pages.map((p) => ({ source_inspection_id: p.sourceId, inspection_id: rescans[p.sourceId] })),
      }),
    onMutate: () => setError(null),
    onSuccess: (repair) => {
      queryClient.setQueryData<RepairVersion[]>(repairKeys.list(code.code_id), (list) => withRepair(list, repair))
      onCompared(repair)
    },
    onError: (e) => setError(errorMessage(e)),
  })

  const scanning = start.isPending || (job !== null && !FINISHED.includes(events.state))
  return {
    pages,
    startUrl,
    setStartUrl,
    rescans,
    events,
    /** The page whose rescan is followed (its progress is shown there). */
    scanningId: scanning ? (job?.sourceId ?? start.variables?.sourceId ?? null) : null,
    error: error ?? (events.state === 'closed' ? 'Lost the connection to the rescan. Rescan the page again.' : null),
    busy: scanning || compare.isPending,
    comparing: compare.isPending,
    allRescanned: pages.every((p) => rescans[p.sourceId]),
    rescan: (sourceId: string) => start.mutate({ sourceId }),
    compare: () => compare.mutate(),
  }
}

// ---------------------------------------------------------------- the repair

export function useRepair(code: TestCodeVersion, onApplied: (applied: RepairApplied) => void) {
  const queryClient = useQueryClient()
  const listKey = repairKeys.list(code.code_id)
  const [message, setMessage] = useState<string | null>(null)
  const [explainJob, setExplainJob] = useState<{ jobId: string; repairId: string } | null>(null)

  const repairsQuery = useQuery({ queryKey: listKey, queryFn: () => listRepairs(code.code_id) })
  const repair = currentRepair(repairsQuery.data ?? [])
  const explanations = Object.values(repair?.explanations ?? {})
  const usage = useSessionUsage(explanations.some((e) => e.response_id) ? code.session_id : null)

  const reload = () => queryClient.invalidateQueries({ queryKey: listKey })
  const store = (next: RepairVersion) =>
    queryClient.setQueryData<RepairVersion[]>(listKey, (list) => withRepair(list, next))

  function onError(error: unknown) {
    const code = errorCode(error)
    if (code === 'version_conflict' || code === 'content_mismatch' || code === 'repair_applied') {
      setMessage(`${errorMessage(error)}. The repair has been reloaded, please check it again.`)
      void reload()
    } else if (code === 'code_changed') {
      setMessage(`${errorMessage(error)}. Compare again: rescan the pages of the latest code version.`)
    } else {
      setMessage(errorMessage(error))
    }
  }

  const explainEvents = useJobEvents(explainJob?.jobId ?? null, maintenanceEventsUrl, {
    onDone: () => {
      void reload()
      void queryClient.invalidateQueries({ queryKey: usageKeys.session(code.session_id) })
    },
    onFailed: (failure) => {
      setMessage(`${failure.message} (${failure.code})`)
      void reload()
    },
  })

  const explain = useMutation({
    mutationFn: (repairId: string) => explainRepair(repairId),
    onSuccess: ({ job_id }, repairId) => setExplainJob({ jobId: job_id, repairId }),
    // explanations are optional: the evidence stays usable without them
    onError: (e) => setMessage(`No explanations: ${errorMessage(e)}`),
  })

  const answer = useMutation({
    mutationFn: ({ target, member, choice }: { target: RepairVersion; member: string; choice: FindingRef | 'none' | 'skip' }) =>
      answerRepair(target.repair_id, { member, choice }, target.version),
    onMutate: () => setMessage(null),
    onSuccess: store,
    onError,
  })

  const approve = useMutation({
    mutationFn: (target: RepairVersion) =>
      approveRepair(target.repair_id, { version: target.version, content_sha256: target.content_sha256 }),
    onMutate: () => setMessage(null),
    onSuccess: async (applied, target) => {
      store({ ...target, applied })
      onApplied(applied)
      await reload()
    },
    onError,
  })

  const explaining = explain.isPending || (explainJob !== null && !FINISHED.includes(explainEvents.state))
  return {
    repair,
    loading: repairsQuery.isPending,
    loadError: repairsQuery.error ? errorMessage(repairsQuery.error) : null,
    message,
    clearMessage: () => setMessage(null),
    usage: usage.data,
    explainEvents,
    explainingId: explaining ? (explainJob?.repairId ?? explain.variables ?? null) : null,
    busy: answer.isPending || approve.isPending,
    answering: answer.isPending ? answer.variables.member : null,
    approving: approve.isPending,
    explain: (repairId: string) => explain.mutate(repairId),
    answer: (target: RepairVersion, member: string, choice: FindingRef | 'none' | 'skip') =>
      answer.mutate({ target, member, choice }),
    approve: (target: RepairVersion) => approve.mutate(target),
  }
}
