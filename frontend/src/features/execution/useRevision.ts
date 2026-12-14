// Feedback on finished tests and the revisions proposed from it (Story 7.3): the open proposals of
// the plan, one revision job at a time, and accept / discard. Nothing changes the plan but accept.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { errorCode, errorMessage, problemLines } from '../../api/client'
import { addFeedback } from '../../api/execution'
import { acceptProposal, discardProposal, listProposals, reviseCase } from '../../api/testDesign'
import type { PlanProposal, TestPlanEditResult, TestPlanVersion } from '../../api/types'
import { usageKeys, useSessionUsage } from '../../api/usage'
import { planKeys } from '../test_design/useTestPlanEditing'
import { useTestPlanJob } from '../test_design/useTestPlanJob'

export interface CaseKey {
  runId: string
  tcId: string
}

export function useRevision(plan: TestPlanVersion) {
  const queryClient = useQueryClient()
  const tpId = plan.tp_id
  const [target, setTarget] = useState<CaseKey | null>(null)
  const [error, setError] = useState<(CaseKey & { text: string }) | null>(null)
  const [accepted, setAccepted] = useState<{ version: number; changed: boolean } | null>(null)

  const proposalsKey = ['planProposals', tpId]
  const proposalsQuery = useQuery({ queryKey: proposalsKey, queryFn: () => listProposals(tpId) })
  const proposals = proposalsQuery.data ?? []
  const usage = useSessionUsage(proposals.length > 0 ? plan.session_id : null)
  const reloadProposals = () => queryClient.invalidateQueries({ queryKey: proposalsKey })

  const job = useTestPlanJob(async () => {
    void queryClient.invalidateQueries({ queryKey: usageKeys.session(plan.session_id) })
    await reloadProposals()
  })

  function fail(key: CaseKey, e: unknown) {
    setError({ ...key, text: [errorMessage(e), ...problemLines(e)].join('\n') })
  }

  const save = useMutation({
    mutationFn: ({ key, text }: { key: CaseKey; text: string }) => addFeedback(key.runId, key.tcId, text),
    onMutate: () => setError(null),
    onSuccess: (_, { key }) => queryClient.invalidateQueries({ queryKey: ['runFeedback', key.runId] }),
    onError: (e, { key }) => fail(key, e),
  })

  /** False when the comment could not be stored (the error is shown on the test). */
  async function saveFeedback(key: CaseKey, text: string): Promise<boolean> {
    try {
      await save.mutateAsync({ key, text })
      return true
    } catch {
      return false
    }
  }

  async function propose(key: CaseKey) {
    setError(null)
    setTarget(key)
    await job.start(() => reviseCase(tpId, key.runId, key.tcId))
  }

  const accept = useMutation({
    mutationFn: ({ proposal }: { proposal: PlanProposal; then?: (result: TestPlanEditResult) => void }) =>
      acceptProposal(tpId, proposal.response_id, plan.version),
    onMutate: () => {
      setError(null)
      setAccepted(null)
    },
    onSuccess: (result, { then }) => {
      queryClient.setQueryData(planKeys.one(tpId), result)
      setAccepted({ version: result.version, changed: result.changed })
      void reloadProposals()
      void queryClient.invalidateQueries({ queryKey: ['testPlans', plan.session_id] })
      then?.(result)
    },
    onError: (e, { proposal }) => {
      fail({ runId: proposal.run_id, tcId: proposal.tc_id }, e)
      if (errorCode(e) === 'version_conflict') void queryClient.invalidateQueries({ queryKey: planKeys.one(tpId) })
      void reloadProposals()
    },
  })

  const discard = useMutation({
    mutationFn: (proposal: PlanProposal) => discardProposal(tpId, proposal.response_id),
    onMutate: () => setError(null),
    onSuccess: reloadProposals,
    onError: (e, proposal) => {
      fail({ runId: proposal.run_id, tcId: proposal.tc_id }, e)
      void reloadProposals()
    },
  })

  return {
    proposals,
    usage: usage.data,
    events: job.events,
    target,
    jobError: job.error,
    error,
    accepted,
    busy: job.running || save.isPending || accept.isPending || discard.isPending,
    saveFeedback,
    propose,
    accept: (proposal: PlanProposal, then?: (result: TestPlanEditResult) => void) => accept.mutate({ proposal, then }),
    discard: (proposal: PlanProposal) => discard.mutate(proposal),
  }
}

export type Revision = ReturnType<typeof useRevision>
