// Loads one test plan (by tp_id), tracks the viewed version vs. the latest, and carries every
// write that acts on the latest version: whole-content edit (If-Match), clarification answer/skip,
// and approve. Mirrors useSessionEditing.ts's conflict handling, keyed on plan version instead of rev.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { errorCode, errorMessage, problemLines } from '../../api/client'
import {
  addPlanClarification,
  answerPlanClarification,
  approvePlan,
  editPlan,
  getPlan,
  listPlanClarification,
  skipPlanClarification,
} from '../../api/testDesign'
import type { Approval, EditPlanRequest, PlanClarificationTurn, TestPlanContent, TestPlanVersion } from '../../api/types'

export const PLAN_CONFLICT_MESSAGE = 'This test plan was updated elsewhere. It has been reloaded, please retry.'

export const planKeys = {
  one: (tpId: string) => ['testPlan', tpId] as const,
  clarification: (tpId: string) => ['testPlanClarification', tpId] as const,
}

function isVersionConflict(error: unknown): boolean {
  return errorCode(error) === 'version_conflict'
}

/** Every precondition/expected result still basis `assumption`, across every case. */
export function assumptionCount(content: TestPlanContent): number {
  let count = 0
  for (const tc of content.cases) {
    for (const item of [...(tc.preconditions ?? []), ...tc.expected]) if (item.basis === 'assumption') count += 1
  }
  return count
}

/** True while the most recent turn is still unanswered and unskipped -- `/clarify` would just
 * re-ask the same item, since the backend only excludes skipped turns, not open ones. */
export function hasOpenTurn(turns: PlanClarificationTurn[]): boolean {
  const last = turns.length > 0 ? turns[turns.length - 1] : null
  return last !== null && last.answer == null && !last.skipped
}

/** Assumptions not yet excluded by an explicit skip turn -- what `/clarify` would still ask about. */
export function openAssumptionCount(content: TestPlanContent, turns: PlanClarificationTurn[]): number {
  const skipped = new Set(turns.filter((t) => t.skipped).map((t) => `${t.tc_id}/${t.path}`))
  let count = 0
  for (const tc of content.cases) {
    ;(tc.preconditions ?? []).forEach((item, i) => {
      if (item.basis === 'assumption' && !skipped.has(`${tc.tc_id}/preconditions[${i}]`)) count += 1
    })
    tc.expected.forEach((item, i) => {
      if (item.basis === 'assumption' && !skipped.has(`${tc.tc_id}/expected[${i}]`)) count += 1
    })
  }
  return count
}

/** Unrenderable checks not excluded by a skip turn: `/clarify` asks about these once no assumption is open. */
export function openUnrenderableCount(plan: TestPlanVersion, turns: PlanClarificationTurn[]): number {
  const skipped = new Set(turns.filter((t) => t.skipped).map((t) => `${t.tc_id}/${t.path}`))
  return plan.unrenderable.filter((item) => !skipped.has(`${item.tc_id}/${item.path}`)).length
}

export function useTestPlanEditing(tpId: string | null) {
  const queryClient = useQueryClient()
  // The version picked for one plan; null (or a pick made on another plan) follows the latest version.
  const [picked, setPicked] = useState<{ tpId: string | null; version: number } | null>(null)
  const viewedVersion = picked !== null && picked.tpId === tpId ? picked.version : null
  const setViewedVersion = (version: number | null) => setPicked(version === null ? null : { tpId, version })
  const [message, setMessage] = useState<string | null>(null)
  const [approval, setApproval] = useState<Approval | null>(null)

  const latestQuery = useQuery({
    queryKey: tpId ? planKeys.one(tpId) : ['testPlan', 'none'],
    queryFn: () => getPlan(tpId!),
    enabled: tpId !== null,
  })
  const latest = latestQuery.data ?? null
  const latestVersion = latest?.version ?? null
  const effectiveVersion = viewedVersion ?? latestVersion
  const isLatest = effectiveVersion === latestVersion

  const viewedQuery = useQuery({
    queryKey: tpId && effectiveVersion ? [...planKeys.one(tpId), effectiveVersion] : ['testPlan', 'none', 'version'],
    queryFn: () => getPlan(tpId!, effectiveVersion ?? undefined),
    enabled: tpId !== null && effectiveVersion !== null && !isLatest,
  })
  const shown: TestPlanVersion | null = isLatest ? latest : (viewedQuery.data ?? null)

  const turnsQuery = useQuery({
    queryKey: tpId ? planKeys.clarification(tpId) : ['testPlanClarification', 'none'],
    queryFn: () => listPlanClarification(tpId!),
    enabled: tpId !== null,
  })
  const turns = turnsQuery.data ?? []

  function storeLatest(result: TestPlanVersion) {
    if (!tpId) return
    queryClient.setQueryData(planKeys.one(tpId), result)
    setViewedVersion(null) // follow the newly-written version
    setApproval(null) // a new version needs its own approval
  }

  function onConflict(error: unknown) {
    if (isVersionConflict(error)) {
      setMessage(PLAN_CONFLICT_MESSAGE)
      if (tpId) void queryClient.invalidateQueries({ queryKey: planKeys.one(tpId) })
    } else {
      // a 422 invalid_plan lists every problem item, so the tester can fix them all in one edit
      setMessage([`Could not save: ${errorMessage(error)}`, ...problemLines(error)].join('\n'))
    }
  }

  const edit = useMutation({
    mutationFn: (body: EditPlanRequest) => {
      if (!tpId || latest === null) throw new Error('the plan is not loaded yet')
      return editPlan(tpId, body, latest.version)
    },
    onMutate: () => setMessage(null),
    onSuccess: storeLatest,
    onError: onConflict,
  })

  const answer = useMutation({
    mutationFn: ({ clrId, text }: { clrId: string; text: string }) => {
      if (!tpId) throw new Error('the plan is not loaded yet')
      return answerPlanClarification(tpId, clrId, text)
    },
    onMutate: () => setMessage(null),
    onSuccess: (result) => {
      storeLatest(result)
      if (tpId) void queryClient.invalidateQueries({ queryKey: planKeys.clarification(tpId) })
    },
    onError: onConflict,
  })

  const skip = useMutation({
    mutationFn: (clrId: string) => {
      if (!tpId) throw new Error('the plan is not loaded yet')
      return skipPlanClarification(tpId, clrId)
    },
    onMutate: () => setMessage(null),
    onSuccess: () => {
      if (tpId) void queryClient.invalidateQueries({ queryKey: planKeys.clarification(tpId) })
    },
    onError: (error) => setMessage(`Could not skip: ${errorMessage(error)}`),
  })

  function reloadTurns() {
    if (tpId) void queryClient.invalidateQueries({ queryKey: planKeys.clarification(tpId) })
  }

  const addTurn = useMutation({
    mutationFn: (responseId: string) => {
      if (!tpId) throw new Error('the plan is not loaded yet')
      return addPlanClarification(tpId, responseId)
    },
    onSuccess: reloadTurns,
    onError: (error) => setMessage(`Could not store the question: ${errorMessage(error)}`),
  })

  const approveMutation = useMutation({
    mutationFn: () => {
      if (!tpId || latest === null) throw new Error('the plan is not loaded yet')
      return approvePlan(tpId, { version: latest.version, content_sha256: latest.content_sha256 })
    },
    onMutate: () => setMessage(null),
    onSuccess: (result) => {
      setApproval(result) // only for the time shown; "approved" itself is read from the plan
      if (tpId) return queryClient.invalidateQueries({ queryKey: planKeys.one(tpId) })
    },
    onError: onConflict,
  })

  return {
    tpId,
    latest,
    latestVersion,
    versions: latest?.versions ?? [],
    viewedVersion: effectiveVersion,
    setViewedVersion: (version: number | null) => setViewedVersion(version === latestVersion ? null : version),
    shown,
    isLatest,
    isLoading: tpId !== null && (latestQuery.isPending || (!isLatest && viewedQuery.isPending)),
    loadError: latestQuery.isError ? errorMessage(latestQuery.error) : null,
    turns,
    assumptionCount: shown ? assumptionCount(shown.content) : 0,
    openAssumptionCount: latest ? openAssumptionCount(latest.content, turns) : 0,
    openUnrenderableCount: latest ? openUnrenderableCount(latest, turns) : 0,
    hasOpenTurn: hasOpenTurn(turns),
    reloadTurns,
    message,
    clearMessage: () => setMessage(null),
    saving: edit.isPending,
    answering: answer.isPending,
    skipping: skip.isPending,
    approving: approveMutation.isPending,
    approval,
    saveEdit: (body: EditPlanRequest) => edit.mutateAsync(body),
    answerTurn: (clrId: string, text: string) => answer.mutateAsync({ clrId, text }),
    skipTurn: (clrId: string) => skip.mutateAsync(clrId),
    addTurn: (responseId: string) => addTurn.mutateAsync(responseId),
    approve: () => approveMutation.mutateAsync(),
    /** Re-reads the latest version (after a restore wrote a new one, Story 9.4) and follows it. */
    reload: () => {
      setMessage(null)
      setApproval(null)
      setViewedVersion(null)
      return tpId ? queryClient.invalidateQueries({ queryKey: planKeys.one(tpId) }) : Promise.resolve()
    },
  }
}

export type TestPlanEditing = ReturnType<typeof useTestPlanEditing>
