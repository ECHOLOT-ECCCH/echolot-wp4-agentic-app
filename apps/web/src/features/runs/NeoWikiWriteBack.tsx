import { Link } from '@tanstack/react-router'
import { ChevronRightIcon, FileTextIcon } from 'lucide-react'
import { useState } from 'react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import { RecordTree } from '@/features/preview/RecordTree'
import { formatCount, formatDate } from '@/lib/format'
import { countsText, outcomeLabel, pendingCount, writeQuestion } from '@/lib/neowiki'
import {
  useMappings,
  useNeoWiki,
  useNeoWikiPreview,
  useNeoWikiWrite,
  useNeoWikiWrites,
  useStartNeoWikiWrite,
} from '@/lib/queries'
import type {
  NeoWikiExample,
  NeoWikiOrigin,
  NeoWikiPreview,
  NeoWikiWriteback,
  RunRecord,
} from '@/lib/types'
import { usePreview } from '@/lib/uiActions'

const EARLIER = 5

const STATUS_STYLES: Record<NeoWikiWriteback['status'], string> = {
  running: 'border-sky-400 text-sky-700 dark:text-sky-300',
  done: 'border-emerald-400 text-emerald-700 dark:text-emerald-300',
  failed: 'border-red-400 text-red-700 dark:text-red-300',
}

const field = 'bg-background h-6 rounded-md border px-1'

/** Writing a run's values back to the NeoWiki records its input came from (PLAN M7.5, M7.11): a
 *  version of the workspace's mapping says where they go; a preview shows what each record would
 *  get, then the write is made under the user's own account after a confirmation. */
export function NeoWikiWriteBack({
  workspaceId,
  run,
  origin,
}: {
  workspaceId: string
  run: RunRecord
  origin: NeoWikiOrigin
}) {
  const [open, setOpen] = useState(false)
  const writes = useNeoWikiWrites(workspaceId, run.id)
  // the write-back started here, or one found running (started before a reload, or by the
  // agent); followed until it ends, and shown with its report after
  const [followedId, setFollowedId] = useState<string | null>(null)
  const newest = writes.data?.[0]
  const runningId = newest?.status === 'running' ? newest.id : null
  if (runningId && runningId !== followedId) setFollowedId(runningId)
  const followed = useNeoWikiWrite(workspaceId, run.id, followedId)
  const running = followed.data?.status === 'running'
  const earlier = (writes.data ?? []).filter((w) => w.id !== followedId).slice(0, EARLIER)

  return (
    <section aria-label="Write back to NeoWiki" className="border-b text-xs">
      <div className="flex items-center gap-2 px-3 py-1.5">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          className="flex items-center gap-1 font-medium hover:underline"
        >
          <ChevronRightIcon
            className={`size-3.5 transition-transform ${open ? 'rotate-90' : ''}`}
          />
          Write back to NeoWiki
        </button>
        {followed.data && running && (
          <span className="text-muted-foreground tabular-nums">
            writing {followed.data.done.toLocaleString()} / {followed.data.total.toLocaleString()}
          </span>
        )}
      </div>
      {/* hidden, not unmounted: the form and its preview stay when the section is folded */}
      <div hidden={!open} className="max-h-[50vh] overflow-y-auto px-3 pb-3">
        <div className="flex flex-col gap-3">
          <WriteForm
            workspaceId={workspaceId}
            run={run}
            origin={origin}
            running={running}
            onStarted={setFollowedId}
          />
          {followed.data && <FollowedWrite write={followed.data} />}
          {earlier.length > 0 && <EarlierWrites writes={earlier} />}
        </div>
      </div>
    </section>
  )
}

function WriteForm({
  workspaceId,
  run,
  origin,
  running,
  onStarted,
}: {
  workspaceId: string
  run: RunRecord
  origin: NeoWikiOrigin
  running: boolean
  onStarted: (writeId: string) => void
}) {
  const status = useNeoWiki()
  const mappings = useMappings(workspaceId)
  const open = usePreview((s) => s.open)
  // null: the latest version
  const [chosen, setChosen] = useState<number | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const preview = useNeoWikiPreview(workspaceId, run.id)
  const start = useStartNeoWikiWrite(workspaceId, run.id)
  const versions = mappings.data ?? []
  const mapping = versions.find((m) => m.version === chosen) ?? versions[0]

  if (mappings.isPending) return <p className="text-muted-foreground">Loading the mapping…</p>
  if (!mapping) {
    return (
      <p className="text-muted-foreground">
        No mapping yet: it says where the run's values go in NeoWiki.{' '}
        <button type="button" className="underline" onClick={() => open({ kind: 'mapping' })}>
          Open the Mapping
        </button>{' '}
        to make one, or ask the agent to draft it.
      </p>
    )
  }
  const version = mapping.version
  // a preview counts only for the version it was made for
  const shown = preview.data && preview.variables === version ? preview.data : null
  const blocked = !status.data
    ? null
    : !status.data.enabled
      ? 'off'
      : !status.data.account
        ? 'no-account'
        : null
  const pending = shown ? pendingCount(shown.counts) : 0

  function runPreview() {
    setProblem(null)
    preview.mutate(version, { onError: (error) => setProblem(error.message) })
  }

  function write(found: NeoWikiPreview) {
    if (!confirm(writeQuestion(found, origin))) return
    setProblem(null)
    start.mutate(version, {
      onSuccess: (started) => {
        onStarted(started.id)
        preview.reset()
      },
      onError: (error) => setProblem(error.message),
    })
  }

  return (
    <>
      <div className="flex flex-wrap items-center gap-2 pt-1">
        <label htmlFor="neowiki-mapping" className="text-muted-foreground">
          Mapping
        </label>
        <select
          id="neowiki-mapping"
          className={field}
          value={version}
          onChange={(e) => setChosen(Number(e.target.value))}
        >
          {versions.map((m, i) => (
            <option key={m.version} value={m.version}>
              v{m.version} · {m.schema_name}
              {i === 0 ? ' · latest' : ''}
            </option>
          ))}
        </select>
        <span className="text-muted-foreground">{mapping.rows.map((r) => r.field).join(', ')}</span>
        <Button size="xs" variant="ghost" onClick={() => open({ kind: 'mapping', version })}>
          Open
        </Button>
      </div>
      {mapping.schema_name !== origin.schema && (
        <p className="text-amber-800 dark:text-amber-300">
          This version is for {mapping.schema_name}; the run's records are {origin.schema}.
        </p>
      )}
      {blocked === 'off' && (
        <p className="text-muted-foreground">NeoWiki is not set up on this server.</p>
      )}
      {blocked === 'no-account' && (
        <p className="text-muted-foreground">
          To write, add your NeoWiki bot password in{' '}
          <Link to="/settings" className="underline">
            Settings → Keys
          </Link>
          .
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button size="xs" variant="outline" disabled={preview.isPending} onClick={runPreview}>
          {preview.isPending ? 'Previewing…' : 'Preview'}
        </Button>
        {shown && (
          <Button
            size="xs"
            disabled={pending === 0 || Boolean(blocked) || running || start.isPending}
            title={running ? 'A write-back of this run is still going on' : undefined}
            onClick={() => write(shown)}
          >
            Write {formatCount(pending, 'change')} to NeoWiki
          </Button>
        )}
      </div>
      {problem && <p className="text-destructive">{problem}</p>}
      {shown && <PreviewResult preview={shown} subjectUrl={origin.subject_url} />}
    </>
  )
}

/** What a write-back would do: the counts, per row of the mapping, and a few records with their
 *  changes shown where they land. */
export function PreviewResult({
  preview,
  subjectUrl,
  compact = false,
}: {
  preview: NeoWikiPreview
  subjectUrl?: string | null
  compact?: boolean
}) {
  return (
    <div className="flex flex-col gap-2" data-testid="neowiki-preview">
      <p>
        <span className="font-medium">
          {formatCount(preview.records, 'record')}, {formatCount(preview.changes, 'change')}:
        </span>{' '}
        {countsText(preview.counts) || 'nothing to do'}
      </p>
      <ul className="flex flex-col gap-0.5">
        {preview.rules.map((rule, i) => (
          <li key={i}>
            <span className="font-medium">{rule.field}</span>
            <span className="text-muted-foreground">: {countsText(rule.counts) || 'nothing'}</span>
          </li>
        ))}
      </ul>
      <p className="text-muted-foreground">
        As of the import. The write checks each change in NeoWiki again right before it makes it.
      </p>
      {preview.examples.length > 0 && (
        <div className="flex flex-col gap-1">
          {preview.examples.slice(0, compact ? 3 : undefined).map((example) => (
            <Example key={example.row} example={example} subjectUrl={subjectUrl} />
          ))}
        </div>
      )}
    </div>
  )
}

function Example({ example, subjectUrl }: { example: NeoWikiExample; subjectUrl?: string | null }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="rounded-md border" data-testid="neowiki-example">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center gap-1 px-2 py-1 text-left"
      >
        <ChevronRightIcon
          className={`size-3 shrink-0 transition-transform ${open ? 'rotate-90' : ''}`}
        />
        <span className="font-medium">{example.title ?? `row ${example.row}`}</span>
        <span className="text-muted-foreground truncate">
          {example.changes.map((c) => `${c.field}: ${outcomeLabel(c.outcome)}`).join(' · ')}
        </span>
      </button>
      {open && (
        <div className="border-t">
          <RecordTree record={example.record} subjectUrl={subjectUrl} changes={example.changes} />
          <ul className="text-muted-foreground flex flex-col gap-0.5 px-3 pb-2">
            {example.changes
              .filter((c) => c.reason)
              .map((c, i) => (
                <li key={i}>
                  {c.field}: {c.reason}
                </li>
              ))}
          </ul>
        </div>
      )}
    </div>
  )
}

/** Opens a write-back's report (JSONL, a link to each change) in the preview. */
function ReportLink({ fileId, label }: { fileId: string; label?: string }) {
  const openFile = usePreview((s) => s.openFile)
  return (
    <Button
      size="xs"
      variant={label ? 'ghost' : 'outline'}
      aria-label={label}
      onClick={() => openFile(fileId)}
    >
      <FileTextIcon /> {label ? 'report' : 'Open the report'}
    </Button>
  )
}

/** The write-back started here, or still running: its progress, then its counts and report. */
function FollowedWrite({ write }: { write: NeoWikiWriteback }) {
  const counts = countsText(write.counts)
  if (write.status === 'running') {
    return (
      <div className="flex flex-col gap-1" data-testid="neowiki-write">
        <p>Writing to NeoWiki by mapping version {write.mapping.version}…</p>
        <div className="flex items-center gap-2">
          <Progress
            value={write.total ? Math.round((write.done / write.total) * 100) : 0}
            className="flex-1"
          />
          <span className="text-muted-foreground tabular-nums">
            {write.total ? `${write.done.toLocaleString()} / ${write.total.toLocaleString()}` : '…'}
          </span>
        </div>
        {counts && <p className="text-muted-foreground">{counts}</p>}
      </div>
    )
  }
  return (
    <div className="flex flex-col gap-1" data-testid="neowiki-write">
      <p>
        <span className="font-medium">
          {write.status === 'done' ? 'Written to NeoWiki' : 'The write-back failed'}
        </span>
        {counts ? `: ${counts}` : '.'}
      </p>
      {write.error && <p className="text-destructive">{write.error}</p>}
      {write.report_file_id && (
        <div>
          <ReportLink fileId={write.report_file_id} />
        </div>
      )}
    </div>
  )
}

function EarlierWrites({ writes }: { writes: NeoWikiWriteback[] }) {
  return (
    <div className="flex flex-col gap-1">
      <h3 className="text-muted-foreground font-medium">Earlier write-backs</h3>
      <ul className="flex flex-col gap-1">
        {writes.map((write) => (
          <li key={write.id} className="flex flex-wrap items-center gap-2">
            <Badge variant="outline" className={STATUS_STYLES[write.status]}>
              {write.status}
            </Badge>
            <span>mapping v{write.mapping.version}</span>
            {countsText(write.counts) && (
              <span className="text-muted-foreground">{countsText(write.counts)}</span>
            )}
            {write.error && <span className="text-destructive">{write.error}</span>}
            <span className="text-muted-foreground ml-auto">{formatDate(write.created_at)}</span>
            {write.report_file_id && (
              <ReportLink
                fileId={write.report_file_id}
                label={`Open the report of ${formatDate(write.created_at)}`}
              />
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}
