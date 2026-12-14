// The code artifact of one test plan: its latest version, the viewed version, that version's
// validation records, and every action on it (generate, validate, verify, swap, approve).
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { ApiRequestError, errorCode, errorMessage } from '../../api/client'
import {
  approveCode,
  codeEventsUrl,
  generateCode,
  getCode,
  getValidation,
  listCode,
  swapLocator,
  validateCode,
  verifyCode,
} from '../../api/codegen'
import type { SwapLocatorRequest, TestCodeVersion } from '../../api/types'
import { useJobEvents } from '../../api/useJobEvents'

const codeKeys = {
  latest: (tpId: string) => ['code', tpId] as const,
  version: (tpId: string, version: number | null) => ['code', tpId, version] as const,
  validation: (codeId: string | null) => ['codeValidation', codeId] as const,
}

/** "tc_1 expected[0]" for each item of a 409 not_renderable. */
function itemList(error: unknown): string {
  if (!(error instanceof ApiRequestError)) return ''
  const details = error.error.details as { items?: { tc_id: string; path: string }[] } | null | undefined
  return (details?.items ?? []).map((item) => `${item.tc_id} ${item.path}`).join(', ')
}

interface VerifyRun {
  jobId: string
  codeId: string
  version: number
}

export function useCode(tpId: string, planVersion: number, onNotRenderable: () => boolean) {
  const queryClient = useQueryClient()
  const [viewedVersion, setViewedVersion] = useState<number | null>(null) // null = follow the latest version
  const [message, setMessage] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  // a not_renderable refusal is about one plan version: it goes away once the plan moves on
  const [refusal, setRefusal] = useState<{ planVersion: number; text: string } | null>(null)
  const [verifyRun, setVerifyRun] = useState<VerifyRun | null>(null)

  const latestQuery = useQuery({ queryKey: codeKeys.latest(tpId), queryFn: () => listCode(tpId) })
  const latest = latestQuery.data?.[0] ?? null
  const isLatest = viewedVersion === null || viewedVersion === latest?.version

  const viewedQuery = useQuery({
    queryKey: codeKeys.version(tpId, viewedVersion),
    queryFn: () => getCode(latest!.code_id, viewedVersion!),
    enabled: latest !== null && !isLatest,
  })
  const shown: TestCodeVersion | null = isLatest ? latest : (viewedQuery.data ?? null)

  const validationQuery = useQuery({
    queryKey: [...codeKeys.validation(shown?.code_id ?? null), shown?.version ?? null],
    queryFn: () => getValidation(shown!.code_id, shown!.version),
    enabled: shown !== null,
  })

  const reloadRecords = (codeId: string) => queryClient.invalidateQueries({ queryKey: codeKeys.validation(codeId) })

  function storeLatest(result: TestCodeVersion) {
    queryClient.setQueryData(codeKeys.latest(tpId), [result])
    setViewedVersion(null)
  }

  function clearMessages() {
    setMessage(null)
    setNotice(null)
    setRefusal(null)
  }

  function onError(error: unknown) {
    if (errorCode(error) === 'version_conflict') {
      setMessage(`${errorMessage(error)}. The code has been reloaded, please retry.`)
      setViewedVersion(null)
      void queryClient.invalidateQueries({ queryKey: codeKeys.latest(tpId) })
      if (latest) void reloadRecords(latest.code_id)
    } else {
      setMessage(errorMessage(error))
    }
  }

  const generate = useMutation({
    mutationFn: (version: number) => generateCode(tpId, version),
    onMutate: clearMessages,
    onSuccess: (result) => {
      storeLatest(result)
      void reloadRecords(result.code_id)
      if (!result.changed) setNotice(`No changes: code version ${result.version} already matches this plan.`)
    },
    onError: (error, version) => {
      if (errorCode(error) !== 'not_renderable') return onError(error)
      const where = onNotRenderable()
        ? 'Answer the clarification question in the Test plan panel above.'
        : 'Their clarification was skipped; edit these checks in the Test plan panel.'
      setRefusal({ planVersion: version, text: `${errorMessage(error)}: ${itemList(error)}. ${where}` })
    },
  })

  const validate = useMutation({
    mutationFn: (code: TestCodeVersion) => validateCode(code.code_id, code.version),
    onMutate: clearMessages,
    // returned, so the button stays busy until the new record is shown
    onSuccess: (record) => reloadRecords(record.code_id),
    onError,
  })

  const events = useJobEvents(verifyRun?.jobId ?? null, codeEventsUrl, {
    // done does not mean passed: the outcome is the new live record
    onDone: () => {
      if (verifyRun) void reloadRecords(verifyRun.codeId)
    },
    onFailed: (failure) => {
      setMessage(`${failure.message} (${failure.code})`)
      if (verifyRun) void reloadRecords(verifyRun.codeId)
    },
  })

  const startVerify = useMutation({
    mutationFn: ({ code, currentPageOf }: { code: TestCodeVersion; currentPageOf?: string }) =>
      verifyCode(code.code_id, code.version, currentPageOf),
    onMutate: () => {
      clearMessages()
      setVerifyRun(null)
    },
    onSuccess: ({ job_id }, { code }) => setVerifyRun({ jobId: job_id, codeId: code.code_id, version: code.version }),
    onError: (error, { code }) => {
      onError(error)
      void reloadRecords(code.code_id) // a refusal for a missing G0 still appends a failed record
    },
  })

  const swap = useMutation({
    mutationFn: ({ code, member, body }: { code: TestCodeVersion; member: string; body: SwapLocatorRequest }) =>
      swapLocator(code.code_id, member, body, code.version),
    onMutate: clearMessages,
    onSuccess: storeLatest,
    onError,
  })

  const approve = useMutation({
    mutationFn: (code: TestCodeVersion) =>
      approveCode(code.code_id, { version: code.version, content_sha256: code.content_sha256 }),
    onMutate: clearMessages,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: codeKeys.latest(tpId) }),
    onError,
  })

  const verifying =
    startVerify.isPending || (verifyRun !== null && !['done', 'failed', 'closed'].includes(events.state))
  const loadFailure = latestQuery.error ?? viewedQuery.error ?? validationQuery.error

  return {
    latest,
    shown,
    isLatest,
    viewedVersion: viewedVersion ?? latest?.version ?? null,
    setViewedVersion: (version: number) => {
      clearMessages()
      setViewedVersion(version === latest?.version ? null : version)
    },
    records: validationQuery.data ?? null,
    events,
    verifyVersion: verifyRun?.version ?? null,
    message:
      message ??
      (refusal?.planVersion === planVersion ? refusal.text : null) ??
      (events.state === 'closed' ? 'Lost the connection to the verification job. Verify again.' : null) ??
      (loadFailure ? errorMessage(loadFailure) : null),
    notice,
    generating: generate.isPending,
    validating: validate.isPending,
    verifying,
    busy: generate.isPending || validate.isPending || verifying || swap.isPending || approve.isPending,
    generate: () => generate.mutate(planVersion),
    validate: (code: TestCodeVersion) => validate.mutate(code),
    verify: (code: TestCodeVersion, currentPageOf?: string) => startVerify.mutate({ code, currentPageOf }),
    swap: (code: TestCodeVersion, member: string, body: SwapLocatorRequest) => swap.mutate({ code, member, body }),
    approve: (code: TestCodeVersion) => approve.mutate(code),
    /** Re-reads the latest version (after a repair appended one, Story 8.6) and follows it. */
    reload: () => {
      clearMessages()
      setViewedVersion(null)
      return queryClient.invalidateQueries({ queryKey: codeKeys.latest(tpId) })
    },
  }
}
