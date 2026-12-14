// The runs of one code artifact: what is approved for the version picked in the Code panel, every
// version's runs (newest first), the live progress of a running one, and G3, run and G4.
import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { errorMessage } from '../../api/client'
import { approveRerun, approveRun, getRunApprovals, listRuns, runEventsUrl, startRun } from '../../api/execution'
import type { Run, StartRunRequest, TestCodeVersion } from '../../api/types'
import { useJobEvents } from '../../api/useJobEvents'
import { openBrowserView } from '../../shell/browserViewEvents'

const RUNNING_POLL_MS = 3000 // in case the event stream is lost

export function useRuns(code: TestCodeVersion, versions: number[]) {
  const queryClient = useQueryClient()
  const codeId = code.code_id
  const version = code.version
  const [started, setStarted] = useState<string | null>(null)
  // a refusal is about the version it was answered for
  const [error, setError] = useState<{ version: number; text: string } | null>(null)

  const approvalsQuery = useQuery({
    queryKey: ['runApprovals', codeId, version],
    queryFn: () => getRunApprovals(codeId, version),
  })
  const runQueries = useQueries({
    queries: versions.map((v) => ({
      queryKey: ['runs', codeId, v],
      queryFn: () => listRuns(codeId, v),
      refetchInterval: (query: { state: { data?: Run[] } }) =>
        query.state.data?.some((run) => run.state === 'running') ? RUNNING_POLL_MS : false,
    })),
  })
  // run ids are time-ordered, so sorting them gives newest first across versions
  const runs = runQueries.flatMap((q) => q.data ?? []).sort((a, b) => (a.run_id < b.run_id ? 1 : -1))
  const running = runs.find((run) => run.state === 'running') ?? null

  const reload = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ['runs', codeId] }),
      queryClient.invalidateQueries({ queryKey: ['runApprovals', codeId] }),
    ])

  // the running run after a reload, else the one just started (its steps stay shown once done)
  const events = useJobEvents(running?.run_id ?? started, runEventsUrl, {
    onDone: () => void reload(),
    onFailed: (failure) => {
      setError({ version, text: `${failure.message} (${failure.code})` })
      void reload()
    },
  })

  const onError = (e: unknown) => setError({ version, text: errorMessage(e) })

  const approve = useMutation({
    mutationFn: (gate: 'G3' | 'G4') =>
      (gate === 'G3' ? approveRun : approveRerun)({ code_id: codeId, version, content_sha256: code.content_sha256 }),
    onMutate: () => setError(null),
    onError,
    // returned, so the buttons stay busy until the new approval is shown
    onSettled: reload,
  })

  const start = useMutation({
    mutationFn: (body: StartRunRequest) => startRun(body),
    onMutate: () => setError(null),
    onSuccess: (result) => {
      setStarted(result.job_id)
      openBrowserView()
    },
    onError,
    onSettled: reload,
  })

  const loaded = approvalsQuery.data !== undefined && runQueries.every((q) => q.data !== undefined)
  const loadFailure = approvalsQuery.error ?? runQueries.find((q) => q.error)?.error

  return {
    runs,
    hasRun: runs.some((run) => run.version === version),
    running,
    events,
    loaded,
    approved: approvalsQuery.data?.approved ?? false,
    rerunApproved: approvalsQuery.data?.rerun_approved ?? false,
    busy: approve.isPending || start.isPending || running !== null,
    error: (error?.version === version ? error.text : null) ?? (loadFailure ? errorMessage(loadFailure) : null),
    approveRun: () => approve.mutate('G3'),
    approveRerun: () => approve.mutate('G4'),
    start: (options: { reuseLogin: boolean; tcIds: string[] | null }) =>
      start.mutate({ code_id: codeId, version, reuse_login: options.reuseLogin, tc_ids: options.tcIds }),
  }
}
