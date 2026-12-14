// The rendered files of one code version: read-only tabs with line numbers. No highlighting
// library; the only highlight is the line of the problem the tester opened.
import { useEffect, useRef } from 'react'
import type { CodeFile } from '../../api/types'

/** The line a problem points at. A new object per click, so the same line scrolls into view again. */
export interface LineFocus {
  path: string
  line: number | null
}

interface CodeFilesProps {
  files: CodeFile[]
  activePath: string | null
  onSelect: (path: string) => void
  focus: LineFocus | null
}

export function CodeFiles({ files, activePath, onSelect, focus }: CodeFilesProps) {
  const active = files.find((f) => f.path === activePath) ?? files[0]
  const lineRef = useRef<HTMLLIElement>(null)
  useEffect(() => {
    lineRef.current?.scrollIntoView?.({ block: 'nearest' })
  }, [focus])

  if (!active) return null
  const lines = active.text.replace(/\n$/, '').split('\n')
  return (
    <div className="code-files">
      <div className="code-tabs" role="tablist" aria-label="Generated files">
        {files.map((file) => (
          <button
            key={file.path}
            type="button"
            role="tab"
            className="code-tab"
            aria-selected={file.path === active.path}
            onClick={() => onSelect(file.path)}
          >
            {file.path}
          </button>
        ))}
      </div>
      <div className="code-scroll" role="tabpanel" aria-label={active.path} tabIndex={0}>
        <ol className="code-lines">
          {lines.map((text, index) => {
            const focused = focus?.path === active.path && focus.line === index + 1
            return (
              <li
                key={index}
                ref={focused ? lineRef : undefined}
                className={focused ? 'code-line code-line-focus' : 'code-line'}
                aria-current={focused ? 'location' : undefined}
              >
                <span className="code-line-number" aria-hidden="true">
                  {index + 1}
                </span>
                <code>{text}</code>
              </li>
            )
          })}
        </ol>
      </div>
    </div>
  )
}
