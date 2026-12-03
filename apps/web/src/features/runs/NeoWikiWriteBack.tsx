import { Link } from '@tanstack/react-router'
import { ChevronRightIcon, FileTextIcon } from 'lucide-react'
import { useState } from 'react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import { CellValue } from '@/features/preview/CellValue'
import { cellTitle } from '@/lib/cells'
import { formatCount, formatDate } from '@/lib/format'
import {
  countsText,
  defaultProperty,
  defaultTemplate,
  outcomeLabel,
  writableProperties,
  writeQuestion,
} from '@/lib/neowiki'
import {
  useNeoWiki,
  useNeoWikiPreview,
  useNeoWikiWrite,
  useNeoWikiWrites,
  useStartNeoWikiWrite,
} from '@/lib/queries'
import type {
  NeoWikiMapping,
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

/** Writing a run's values back to the NeoWiki records its input came from (PLAN M7.5): which
 *  property gets which value, a preview of what each record would get, then the write, made
 *  under the user's own account after a confirmation. */
export function NeoWikiWriteBack({
  workspaceId,
  run,
  origin,
  outputColumns,
}: {
  workspaceId: string
  run: RunRecord
  origin: NeoWikiOrigin
  outputColumns: string[]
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
            outputColumns={outputColumns}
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
  outputColumns,
  running,
  onStarted,
}: {
  workspaceId: string
  run: RunRecord
  origin: NeoWikiOrigin
  outputColumns: string[]
  running: boolean
  onStarted: (writeId: string) => void
}) {
  const status = useNeoWiki()
  const properties = writableProperties(origin)
  const [property, setProperty] = useState(() => defaultProperty(properties))
  const [source, setSource] = useState<'decision' | 'column'>('decision')
  const [column, setColumn] = useState<string | null>(null)
  // null: the default for the property and the source
  const [template, setTemplate] = useState<string | null>(null)
  const [replace, setReplace] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const preview = useNeoWikiPreview(workspaceId, run.id)
  const start = useStartNeoWikiWrite(workspaceId, run.id)

  if (properties.length === 0) {
    return (
      <p className="text-muted-foreground">
        The Schema {origin.schema} has no property a write-back can set yet (url, text, select, date
        or number).
      </p>
    )
  }

  const type = properties.find((p) => p.name === property)?.type ?? ''
  const mapping: NeoWikiMapping = {
    property,
    source,
    ...(source === 'column' ? { column: column ?? outputColumns[0] ?? '' } : {}),
    template: template ?? defaultTemplate(source, type),
    replace,
  }
  // a preview counts only for the mapping it was made for
  const shown =
    preview.data && JSON.stringify(preview.variables) === JSON.stringify(mapping)
      ? preview.data
      : null
  const blocked = !status.data
    ? null
    : !status.data.enabled
      ? 'off'
      : !status.data.account
        ? 'no-account'
        : null

  function runPreview() {
    setProblem(null)
    preview.mutate(mapping, { onError: (error) => setProblem(error.message) })
  }

  function write(found: NeoWikiPreview) {
    if (!confirm(writeQuestion(found, origin))) return
    setProblem(null)
    start.mutate(mapping, {
      onSuccess: (started) => {
        onStarted(started.id)
        preview.reset()
      },
      onError: (error) => setProblem(error.message),
    })
  }

  return (
    <>
      <div className="grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-2 gap-y-1.5 pt-1">
        <label htmlFor="neowiki-property" className="text-muted-foreground">
          Property
        </label>
        <select
          id="neowiki-property"
          className={`${field} justify-self-start`}
          value={property}
          onChange={(e) => {
            setProperty(e.target.value)
            setTemplate(null)
          }}
        >
          {properties.map((p) => (
            <option key={p.name} value={p.name}>
              {p.name} ({p.type})
            </option>
          ))}
        </select>
        <label htmlFor="neowiki-source" className="text-muted-foreground">
          Source
        </label>
        <div className="flex flex-wrap items-center gap-1">
          <select
            id="neowiki-source"
            className={field}
            value={source}
            onChange={(e) => {
              setSource(e.target.value === 'column' ? 'column' : 'decision')
              setTemplate(null)
            }}
          >
            <option value="decision">the reviewer's decision</option>
            <option value="column" disabled={outputColumns.length === 0}>
              an output column
            </option>
          </select>
          {source === 'column' && (
            <select
              aria-label="Output column"
              className={field}
              value={mapping.column}
              onChange={(e) => setColumn(e.target.value)}
            >
              {outputColumns.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          )}
        </div>
        <label htmlFor="neowiki-template" className="text-muted-foreground">
          Template
        </label>
        <input
          id="neowiki-template"
          className={`${field} px-2 font-mono`}
          value={mapping.template}
          onChange={(e) => setTemplate(e.target.value)}
          title="{qid} or {value} stands for the value"
        />
      </div>
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={replace} onChange={(e) => setReplace(e.target.checked)} />
        replace values NeoWiki already has
      </label>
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
            disabled={
              (shown.counts.write ?? 0) === 0 || Boolean(blocked) || running || start.isPending
            }
            title={running ? 'A write-back of this run is still going on' : undefined}
            onClick={() => write(shown)}
          >
            Write {formatCount(shown.counts.write ?? 0, 'value')} to NeoWiki
          </Button>
        )}
      </div>
      {problem && <p className="text-destructive">{problem}</p>}
      {shown && <PreviewResult preview={shown} />}
    </>
  )
}

function PreviewResult({ preview }: { preview: NeoWikiPreview }) {
  const cell = 'max-w-72 truncate border-b px-2 py-1'
  return (
    <div className="flex flex-col gap-2" data-testid="neowiki-preview">
      <p>
        <span className="font-medium">{formatCount(preview.total, 'record')}:</span>{' '}
        {countsText(preview.counts) || 'nothing to do'}
      </p>
      <p className="text-muted-foreground">
        As of the import. The write checks each record in NeoWiki again right before it changes it.
      </p>
      {preview.examples.length > 0 && (
        <table className="w-max min-w-full border-separate border-spacing-0">
          <thead>
            <tr>
              {['title', 'value', 'outcome', 'reason'].map((h) => (
                <th key={h} className="border-b px-2 py-1 text-left font-medium">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {preview.examples.map((example) => (
              <tr key={example.row}>
                <td className={cell} title={example.title ?? ''}>
                  {example.record_url ? (
                    <a
                      href={example.record_url}
                      target="_blank"
                      rel="noreferrer"
                      className="underline underline-offset-2"
                    >
                      {example.title ?? `row ${example.row}`}
                    </a>
                  ) : (
                    (example.title ?? `row ${example.row}`)
                  )}
                </td>
                <td className={cell} title={cellTitle(example.value)}>
                  <CellValue value={example.value} />
                </td>
                <td className={cell}>{outcomeLabel(example.outcome)}</td>
                <td className={`${cell} text-muted-foreground`} title={example.reason}>
                  {example.reason}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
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
        <p>Writing {write.mapping.property} to NeoWiki…</p>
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
            <span>{write.mapping.property}</span>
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
