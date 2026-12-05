import { useState } from 'react'
import type { Modality } from '@/shared/modality'
import { fetchSignalRevisions, fetchSignalVersions, restoreSignalVersion } from '../api'
import type { SignalRevision, SignalVersion } from '../api'
import { JsonPreview } from './fields'
import { errorMessage } from '../lib'

const ACTION_LABELS: Record<SignalVersion['action'], string> = {
  seed: 'default', create: 'created', update: 'edited', revert: 'restored',
}

/** The fields where ``content`` differs from ``current``, as {field: {this, current}}. */
function differences(content: Record<string, unknown>, current: Record<string, unknown>) {
  const changed: Record<string, { thisVersion: unknown; current: unknown }> = {}
  for (const field of new Set([...Object.keys(content), ...Object.keys(current)])) {
    if (JSON.stringify(content[field]) !== JSON.stringify(current[field])) changed[field] = { thisVersion: content[field], current: current[field] }
  }
  return changed
}

type Entry = { kind: 'version'; at: string; version: SignalVersion } | { kind: 'event'; at: string; revision: SignalRevision }

/**
 * Every version of one signal, or of the correctness question (``subject="directive"``), newest first.
 * A version is a content change; archive and restore are listed between versions without a number.
 * Any older version can be restored: its content becomes the next version.
 */
export function RevisionHistory({ modality, subject, currentVersion, onRestored }: {
  modality: Modality
  subject: string
  currentVersion: number
  onRestored: () => void
}) {
  const [entries, setEntries] = useState<Entry[] | null>(null)
  const [error, setError] = useState('')
  const [confirming, setConfirming] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')

  const load = () => {
    Promise.all([fetchSignalVersions(modality, subject), fetchSignalRevisions(modality, subject)]).then(([versions, revisions]) => {
      const events = revisions.filter((revision) => revision.action === 'archive' || revision.action === 'restore')
      setEntries([
        ...versions.map((version): Entry => ({ kind: 'version', at: version.createdAt, version })),
        ...events.map((revision): Entry => ({ kind: 'event', at: revision.createdAt, revision })),
      ].sort((a, b) => b.at.localeCompare(a.at)))
      setError('')
    }).catch((reason: unknown) => setError(errorMessage(reason)))
  }

  const restore = async (version: number) => {
    setBusy(true)
    setMessage('')
    try {
      const restored = await restoreSignalVersion(modality, subject, version, currentVersion)
      setMessage(`v${restored.version} now has v${version}'s content. Applies to the next evaluation.`)
      setConfirming(null)
      onRestored()
      load()
    } catch (reason) {
      setMessage(errorMessage(reason))
    } finally {
      setBusy(false)
    }
  }

  const current = entries?.find((entry): entry is Extract<Entry, { kind: 'version' }> =>
    entry.kind === 'version' && entry.version.version === currentVersion)?.version
  return (
    <details className="signal-trace-raw" onToggle={(event) => {
      if ((event.currentTarget as HTMLDetailsElement).open) load()
    }}>
      <summary>Versions</summary>
      {error ? <p className="admin-field-error">{error}</p> : null}
      {message ? <p className="tune-footnote" role="status">{message}</p> : null}
      {entries?.length === 0 ? <p className="tune-footnote">No versions recorded.</p> : null}
      {entries?.length ? (
        <ol className="admin-revisions">
          {entries.map((entry) => entry.kind === 'event' ? (
            <li key={`event-${entry.revision.id}`} className="admin-revision-event">
              <span>{entry.revision.action === 'archive' ? 'Archived' : 'Restored to active'}</span>{' '}
              <span>{new Date(entry.at).toLocaleString()}</span>
            </li>
          ) : (
            <li key={`v${entry.version.version}`}>
              <strong>v{entry.version.version}</strong>{' '}
              {entry.version.version === currentVersion ? <span className="admin-badge">current</span> : null}{' '}
              <span>
                {ACTION_LABELS[entry.version.action]}
                {entry.version.restoredFrom ? ` from v${entry.version.restoredFrom}` : ''}
                {' · '}{new Date(entry.at).toLocaleString()}
                {' · '}graded {entry.version.graded} {entry.version.graded === 1 ? 'answer' : 'answers'}
              </span>
              {entry.version.version !== currentVersion ? (
                <>
                  <details>
                    <summary>Differences from v{currentVersion}</summary>
                    <JsonPreview value={differences(entry.version.content, current?.content ?? {})} />
                  </details>
                  {confirming === entry.version.version ? (
                    <span className="admin-revision-confirm">
                      <button type="button" disabled={busy} onClick={() => void restore(entry.version.version)}>
                        Make v{currentVersion + 1} from v{entry.version.version}
                      </button>
                      <button type="button" className="secondary" disabled={busy} onClick={() => setConfirming(null)}>Cancel</button>
                    </span>
                  ) : (
                    <button type="button" className="secondary" onClick={() => setConfirming(entry.version.version)}>
                      Restore v{entry.version.version}
                    </button>
                  )}
                </>
              ) : null}
            </li>
          ))}
        </ol>
      ) : null}
    </details>
  )
}
