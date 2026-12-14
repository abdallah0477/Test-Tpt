// Folds the unchanged lines of a line diff to a few lines of context around each change (Story 9.4).
import type { DiffLine, VersionInfo, VersionKind } from '../../api/types'

/** Unchanged lines kept before and after each change. */
export const CONTEXT_LINES = 3

export type DiffRow = { kind: 'line'; line: DiffLine } | { kind: 'fold'; id: number; lines: DiffLine[] }

/**
 * Every changed line, with up to `context` unchanged lines on each side of it; each longer run of
 * unchanged lines becomes one fold. A run of a single hidden line is shown instead of folded.
 */
export function foldUnchanged(lines: DiffLine[], context = CONTEXT_LINES): DiffRow[] {
  const rows: DiffRow[] = []
  let folds = 0
  let i = 0
  while (i < lines.length) {
    if (lines[i].op !== 'same') {
      rows.push({ kind: 'line', line: lines[i] })
      i += 1
      continue
    }
    let end = i
    while (end < lines.length && lines[end].op === 'same') end += 1
    const run = lines.slice(i, end)
    const keepBefore = i === 0 ? 0 : context // context after the change above
    const keepAfter = end === lines.length ? 0 : context // context before the change below
    const hidden = run.length - keepBefore - keepAfter
    if (hidden < 2) {
      for (const line of run) rows.push({ kind: 'line', line })
    } else {
      for (const line of run.slice(0, keepBefore)) rows.push({ kind: 'line', line })
      rows.push({ kind: 'fold', id: folds++, lines: run.slice(keepBefore, run.length - keepAfter) })
      for (const line of run.slice(run.length - keepAfter)) rows.push({ kind: 'line', line })
    }
    i = end
  }
  return rows
}

/** The approval gates shown for each kind: G1 for a plan; G2 (code) and G3 (run) for code. */
export const SHOWN_GATES: Record<VersionKind, string[]> = { test_plan: ['G1'], test_code: ['G2', 'G3'] }

/** "plan", "code": how an artifact kind is named in the UI. */
export const NOUN: Record<string, string> = { test_plan: 'plan', test_code: 'code', repair: 'repair' }

/** "plan v2", or "v2" for a version of the same artifact. */
export function refText(ref: VersionInfo['derived_from'][number], kind: VersionKind, id: string): string {
  if (ref.kind === kind && ref.id === id) return `v${ref.version}`
  return `${NOUN[ref.kind] ?? ref.kind} v${ref.version}`
}
