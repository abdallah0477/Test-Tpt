// Runs one test_design job at a time (generate or clarify): start -> follow SSE -> onDone(data).
// Mirrors useAssistantJob.ts; generic over which job is started so one hook instance per job (generate, clarify).
import { useState } from 'react'
import { planEventsUrl } from '../../api/testDesign'
import { errorCode, errorMessage } from '../../api/client'
import type { DoneData, PlanJob } from '../../api/types'
import { useJobEvents } from '../../api/useJobEvents'

const FRIENDLY: Record<string, string> = {
  scope_empty: 'Select Findings into the Scope first.',
  no_inspection: 'Inspect a page first.',
  needs_clarification: 'The Testing goal is not clear enough yet; answer or skip a clarification question first.',
  model_unavailable: 'The local model is not reachable. Check that Ollama is running, then try again.',
  model_error: 'The model returned an error. Try again.',
  no_valid_cases: 'No test case passed validation. Try again.',
  no_open_assumptions: 'There are no open assumptions left to clarify.',
  no_question: 'No clarification question passed validation. Try again.',
}

export function testPlanError(error: unknown): string {
  const code = errorCode(error)
  return (code && FRIENDLY[code]) || errorMessage(error)
}

export function useTestPlanJob(onDone?: (data: DoneData) => void | Promise<void>) {
  const [job, setJob] = useState<PlanJob | null>(null)
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const events = useJobEvents(job?.job_id ?? null, planEventsUrl, {
    onDone: async (data) => {
      try {
        await onDone?.(data)
      } catch (e) {
        setError(testPlanError(e))
      }
    },
    onFailed: (failure) => setError(FRIENDLY[failure.code] ?? `${failure.message} (${failure.code})`),
  })

  async function start(fn: () => Promise<PlanJob>): Promise<PlanJob | null> {
    setError(null)
    setStarting(true)
    try {
      const started = await fn()
      setJob(started)
      return started
    } catch (e) {
      setError(testPlanError(e))
      return null
    } finally {
      setStarting(false)
    }
  }

  const running = starting || (job !== null && !['done', 'failed', 'closed'].includes(events.state))
  return { job, events, running, error, setError, start }
}
