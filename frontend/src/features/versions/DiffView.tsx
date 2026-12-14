// A version diff in one column (Story 9.4): added lines green with "+", removed lines red with "−",
// unchanged lines folded to a few lines of context. One block per file; only changed files open.
import { useState } from 'react'
import type { FileDiff, VersionDiff } from '../../api/types'
import { plural } from '../usage/usageFormat'
import { foldUnchanged } from './diffRows'

const SIGN = { added: '+', removed: '−', same: ' ' } as const
const STATUS = { same: 'unchanged', modified: 'changed', added: 'added', removed: 'removed' } as const

function FileBlock({ file }: { file: FileDiff }) {
  const [shownFolds, setShownFolds] = useState<Set<number>>(new Set())
  const rows = foldUnchanged(file.lines)

  return (
    <details className="diff-file" open={file.status !== 'same'}>
      <summary>
        <code>{file.path}</code> <span className="muted">{STATUS[file.status]}</span>
        {file.added > 0 && <span className="diff-count diff-count-added">+{file.added}</span>}
        {file.removed > 0 && <span className="diff-count diff-count-removed">−{file.removed}</span>}
      </summary>
      <ol className="diff-lines" aria-label={`Differences in ${file.path}`}>
        {rows.flatMap((row) => {
          if (row.kind === 'fold' && !shownFolds.has(row.id)) {
            return [
              <li key={`fold-${row.id}`} className="diff-fold">
                <button
                  type="button"
                  className="diff-fold-button"
                  onClick={() => setShownFolds((s) => new Set(s).add(row.id))}
                >
                  Show {plural(row.lines.length, 'unchanged line')}
                </button>
              </li>,
            ]
          }
          const lines = row.kind === 'fold' ? row.lines : [row.line]
          return lines.map((line) => (
            <li
              key={`${line.op}-${line.old_line ?? ''}-${line.new_line ?? ''}`}
              className={`diff-line diff-${line.op}`}
              data-op={line.op}
            >
              <span className="diff-sign" aria-hidden="true">
                {SIGN[line.op]}
              </span>
              <span className="diff-text">
                {line.op !== 'same' && <span className="visually-hidden">{line.op === 'added' ? 'added: ' : 'removed: '}</span>}
                {line.text}
              </span>
            </li>
          ))
        })}
      </ol>
    </details>
  )
}

export function DiffView({ diff }: { diff: VersionDiff }) {
  if (diff.identical) {
    return (
      <p className="muted" role="status">
        These versions are identical.
      </p>
    )
  }
  return (
    <div className="diff-view">
      <p className="diff-summary" role="status">
        v{diff.from_version} → v{diff.to_version}: {plural(diff.added, 'line')} added, {plural(diff.removed, 'line')} removed
      </p>
      {diff.files.map((file) => (
        <FileBlock key={file.path} file={file} />
      ))}
    </div>
  )
}
