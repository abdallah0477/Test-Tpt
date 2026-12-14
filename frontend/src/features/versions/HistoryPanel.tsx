// History of one test plan or one code artifact (Story 9.4), opened in place by the "History" button
// of the Test plan and Code panels: the version list with approvals, a unified diff of two versions,
// and "Restore as new version" on older ones. Restoring appends a new, unapproved latest version;
// the owning panel is told so it follows it. A 409 means another tab moved the artifact on first.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { errorCode, errorMessage } from '../../api/client'
import type { RestoreResult, VersionInfo, VersionKind } from '../../api/types'
import { diffVersions, listVersions, restoreVersion, versionKeys } from '../../api/versions'
import { DiffView } from './DiffView'
import { NOUN, refText, SHOWN_GATES } from './diffRows'

interface HistoryPanelProps {
  kind: VersionKind
  id: string
  /** Changes whenever the owning panel's latest version or its approval changes: reloads the list. */
  refreshKey: string
  /** After a restore wrote (or found) the latest version: the owning panel reloads and follows it. */
  onRestored: (result: RestoreResult) => void | Promise<unknown>
  /** After a 409: the owning panel reloads its latest version too. */
  onConflict: () => void
}

/** What must happen again to a restored version before it can be used. */
function againText(kind: VersionKind): string {
  return kind === 'test_plan'
    ? 'It is not approved: it must be approved (G1) again.'
    : 'It is not approved and has no check results: it must be checked (validated and verified) and approved (G2) again before it can run.'
}

function VersionItem({
  info,
  kind,
  id,
  isLatest,
  canRestore,
  confirming,
  busy,
  onAsk,
  onCancel,
  onConfirm,
  nextVersion,
}: {
  info: VersionInfo
  kind: VersionKind
  id: string
  isLatest: boolean
  canRestore: boolean
  confirming: boolean
  busy: boolean
  onAsk: () => void
  onCancel: () => void
  onConfirm: () => void
  nextVersion: number
}) {
  const gates = [...new Set(info.approvals.map((a) => a.gate).filter((g) => SHOWN_GATES[kind].includes(g)))]
  // the plan, code or repair it came from; the scanned pages behind it are left out (they read as noise)
  const derived = info.derived_from.filter(
    (ref) => ref.kind in NOUN && !(ref.kind === kind && ref.id === id && ref.version === info.restored_from),
  )
  return (
    <li className="version-item" aria-label={`Version ${info.version}`}>
      <div className="version-item-head">
        <strong>v{info.version}</strong>
        {isLatest && <span className="badge">latest</span>}
        {gates.map((gate) => {
          const at = info.approvals.find((a) => a.gate === gate)?.approved_at
          return (
            <span key={gate} className="badge badge-approved" title={at ? `approved ${new Date(at).toLocaleString()}` : undefined}>
              {gate}
            </span>
          )
        })}
      </div>
      <div className="version-item-meta muted">
        {new Date(info.created_at).toLocaleString()} · by {info.created_by}
        {info.restored_from != null && <> · restored from v{info.restored_from}</>}
        {derived.length > 0 && <> · from {derived.map((ref) => refText(ref, kind, id)).join(', ')}</>}
      </div>
      {canRestore && !confirming && (
        <button type="button" className="btn btn-small" disabled={busy} onClick={onAsk}>
          Restore as new version
        </button>
      )}
      {confirming && (
        <div className="version-confirm" role="group" aria-label={`Restore version ${info.version}`}>
          <p>
            Restore v{info.version} as a new version v{nextVersion}? {againText(kind)}
          </p>
          <div className="goal-actions">
            <button type="button" className="btn btn-primary btn-small" disabled={busy} onClick={onConfirm}>
              {busy ? 'Restoring…' : `Restore v${info.version}`}
            </button>
            <button type="button" className="btn btn-small" disabled={busy} onClick={onCancel}>
              Cancel
            </button>
          </div>
        </div>
      )}
    </li>
  )
}

export function HistoryPanel({ kind, id, refreshKey, onRestored, onConflict }: HistoryPanelProps) {
  const queryClient = useQueryClient()
  const noun = NOUN[kind]
  // the two compared versions, as picked for one latest version; a new latest resets them
  const [picked, setPicked] = useState<{ basis: number; from: number; to: number } | null>(null)
  const [confirming, setConfirming] = useState<number | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const list = useQuery({
    queryKey: [...versionKeys.list(kind, id), refreshKey],
    queryFn: () => listVersions(kind, id),
    placeholderData: (previous) => previous, // keep the list on screen while it reloads
  })
  const versions = list.data?.versions ?? []
  const latest = versions.at(-1) ?? null
  const several = versions.length > 1
  const fallback = several ? { from: versions[versions.length - 2].version, to: latest!.version } : null
  const compare = picked !== null && picked.basis === latest?.version ? picked : fallback

  const diff = useQuery({
    queryKey: compare ? versionKeys.diff(kind, id, compare.from, compare.to) : ['versionDiff', 'none'],
    queryFn: () => diffVersions(kind, id, compare!.from, compare!.to),
    enabled: compare !== null,
    staleTime: Infinity, // stored versions never change
  })

  const reloadList = () => queryClient.invalidateQueries({ queryKey: versionKeys.list(kind, id) })

  const restore = useMutation({
    mutationFn: (version: number) => {
      if (!latest) throw new Error(`the ${noun} history is not loaded yet`)
      return restoreVersion(kind, id, version, latest.version)
    },
    onMutate: () => {
      setMessage(null)
      setNotice(null)
    },
    onSuccess: async (result, version) => {
      setConfirming(null)
      setPicked(null)
      setNotice(
        result.changed
          ? `Restored v${version} as v${result.version}, now the latest version. ${againText(kind)}`
          : `v${version} has the same content as the latest version v${result.version}; nothing was written.`,
      )
      await Promise.all([reloadList(), onRestored(result)])
    },
    onError: async (error) => {
      setConfirming(null)
      if (errorCode(error) === 'version_conflict') {
        setMessage(`The ${noun} changed in another tab or window. Its history has been reloaded; check it and try again.`)
        onConflict()
        await reloadList()
      } else {
        setMessage(`Could not restore: ${errorMessage(error)}`)
      }
    },
  })

  function pick(side: 'from' | 'to', version: number) {
    if (!compare || !latest) return
    setPicked({ basis: latest.version, ...compare, [side]: version })
  }

  return (
    <section className="version-history" aria-label={`History of the ${noun}`}>
      {message && (
        <p className="field-error" role="alert">
          {message}
        </p>
      )}
      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}
      {list.isPending ? (
        <p className="muted">Loading history...</p>
      ) : list.isError ? (
        <p className="field-error">Could not load the history: {errorMessage(list.error)}</p>
      ) : (
        <>
          {!several && <p className="muted">Only one version so far: nothing to compare or restore.</p>}
          <ol className="version-list" aria-label="Versions">
            {[...versions].reverse().map((info) => (
              <VersionItem
                key={info.version}
                info={info}
                kind={kind}
                id={id}
                isLatest={info.version === latest?.version}
                canRestore={several && info.version !== latest?.version}
                confirming={confirming === info.version}
                busy={restore.isPending}
                onAsk={() => {
                  setConfirming(info.version)
                  setNotice(null)
                }}
                onCancel={() => setConfirming(null)}
                onConfirm={() => restore.mutate(info.version)}
                nextVersion={(latest?.version ?? 0) + 1}
              />
            ))}
          </ol>

          {compare && (
            <div className="version-compare">
              <h3>Compare</h3>
              <div className="version-compare-pickers">
                {(['from', 'to'] as const).map((side) => (
                  <label key={side} className="test-plan-version-picker">
                    {side === 'from' ? 'From' : 'To'}
                    <select value={compare[side]} onChange={(e) => pick(side, Number(e.target.value))}>
                      {versions.map((v) => (
                        <option key={v.version} value={v.version}>
                          v{v.version}
                          {v.version === latest?.version ? ' (latest)' : ''}
                        </option>
                      ))}
                    </select>
                  </label>
                ))}
              </div>
              {diff.isPending ? (
                <p className="muted">Comparing...</p>
              ) : diff.isError ? (
                <p className="field-error">Could not compare: {errorMessage(diff.error)}</p>
              ) : (
                <DiffView key={`${compare.from}-${compare.to}`} diff={diff.data} />
              )}
            </div>
          )}
        </>
      )}
    </section>
  )
}
