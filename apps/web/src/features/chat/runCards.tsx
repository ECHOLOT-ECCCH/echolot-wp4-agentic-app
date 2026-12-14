import { PlayIcon } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { PreviewResult } from '@/features/runs/NeoWikiWriteBack'
import { formatCount } from '@/lib/format'
import { IF_EMPTY_LABELS, IF_SET_LABELS } from '@/lib/neowiki'
import { useFiles, useNeoWiki, useNeoWikiPreviewOf, useScripts } from '@/lib/queries'
import { usePreview } from '@/lib/uiActions'

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

function parseArgs(argsText?: string): Record<string, unknown> {
  try {
    const parsed: unknown = JSON.parse(argsText ?? '{}')
    return parsed && typeof parsed === 'object' ? (parsed as Record<string, unknown>) : {}
  } catch {
    return {} // still streaming
  }
}

/** What the user approves for submit_run: the purpose, the records, the script and its services. */
export function SubmitRunArgs({
  argsText,
  workspaceId,
}: {
  argsText?: string
  workspaceId: string
}) {
  const args = parseArgs(argsText)
  const files = useFiles(workspaceId)
  const scripts = useScripts(workspaceId)
  const file = files.data?.find((f) => f.id === args.file_id)
  const version = typeof args.script_version === 'number' ? args.script_version : undefined
  const script = version ? scripts.data?.find((s) => s.version === version) : scripts.data?.[0]
  const total = file?.meta.record_count
  const limit = typeof args.limit === 'number' ? args.limit : undefined
  const records =
    limit !== undefined
      ? `the first ${formatCount(Math.min(limit, total ?? limit), 'record')}`
      : total !== undefined
        ? `all ${formatCount(total, 'record')}`
        : 'all records'
  return (
    <div className="flex flex-col gap-1 px-3 py-2 text-sm" data-testid="submit-run-args">
      {typeof args.purpose === 'string' && <p className="font-medium">{args.purpose}</p>}
      <p className="text-muted-foreground text-xs">
        Runs script {script ? `v${script.version}` : '(latest)'} on {records} of{' '}
        {file?.name ?? 'the file'}.
      </p>
      {script && (
        <p className="text-muted-foreground flex flex-wrap items-center gap-1 text-xs">
          Calls:{' '}
          {script.services.length === 0
            ? 'no services'
            : script.services.map((name) => (
                <Badge key={name} variant="outline">
                  {name}
                </Badge>
              ))}
        </p>
      )}
    </div>
  )
}

/** What the user approves for service_call: the purpose and the exact request that goes out. */
export function ServiceCallArgs({ argsText }: { argsText?: string }) {
  const args = parseArgs(argsText)
  const method = args.method === 'GET' ? 'GET' : 'POST'
  const service = typeof args.service === 'string' ? args.service : 'a service'
  const path = typeof args.path === 'string' ? args.path : ''
  const params =
    args.params && typeof args.params === 'object' ? (args.params as Record<string, unknown>) : {}
  const query = new URLSearchParams(
    Object.entries(params).map(([key, value]) => [key, String(value)]),
  ).toString()
  const body =
    args.body === undefined || args.body === null ? null : JSON.stringify(args.body, null, 2)
  return (
    <div className="flex flex-col gap-1 px-3 py-2 text-sm" data-testid="service-call-args">
      {typeof args.purpose === 'string' && <p className="font-medium">{args.purpose}</p>}
      <p className="text-muted-foreground flex flex-wrap items-center gap-1 text-xs">
        Sends one request to <Badge variant="outline">{service}</Badge>
        <code>
          {method} {path}
          {query ? `?${query}` : ''}
        </code>
      </p>
      {body && <pre className="bg-muted max-h-48 overflow-auto rounded p-2 text-xs">{body}</pre>}
    </div>
  )
}

/** What the user approves for neowiki_write_back: the purpose, the wiki, the version of the
 *  mapping, and, while the card waits for Allow or Deny, what the write would do with each
 *  record. Allowing it approves the mapping (DECISIONS 2026-12-03). */
export function NeoWikiWriteBackArgs({
  argsText,
  workspaceId,
  awaitingDecision = false,
}: {
  argsText?: string
  workspaceId: string
  awaitingDecision?: boolean
}) {
  const args = parseArgs(argsText)
  const neowiki = useNeoWiki()
  const runId = typeof args.run_id === 'string' ? args.run_id.trim() : ''
  const version = typeof args.mapping_version === 'number' ? args.mapping_version : null
  const url = neowiki.data?.url
  return (
    <div className="flex flex-col gap-1 px-3 py-2 text-sm" data-testid="neowiki-write-back-args">
      {typeof args.purpose === 'string' && <p className="font-medium">{args.purpose}</p>}
      <p className="text-muted-foreground text-xs">
        Writes to NeoWiki{url ? ` at ${url}` : ''} by{' '}
        {version ? `mapping version ${version}` : 'the latest version of the mapping'}: each change
        an edit under your account. Allowing it approves the mapping.
      </p>
      {awaitingDecision &&
        (UUID_RE.test(runId) ? (
          <WriteBackPreview workspaceId={workspaceId} runId={runId} version={version} />
        ) : (
          <p className="text-muted-foreground text-xs">No preview: the call names no valid run.</p>
        ))}
    </div>
  )
}

/** What the write would do, as of the import; Allow and Deny stay usable either way. */
function WriteBackPreview({
  workspaceId,
  runId,
  version,
}: {
  workspaceId: string
  runId: string
  version: number | null
}) {
  const preview = useNeoWikiPreviewOf(workspaceId, runId, version)
  if (preview.isPending) {
    return <p className="text-muted-foreground text-xs">Checking what it would write…</p>
  }
  if (preview.isError) {
    return (
      <div className="flex flex-col gap-1 text-xs">
        <p className="text-destructive">No preview: {preview.error.message}</p>
        <p className="text-muted-foreground">
          You can still decide: the write checks every change in NeoWiki again.
        </p>
      </div>
    )
  }
  const found = preview.data
  return (
    <div className="flex flex-col gap-2 text-xs" data-testid="neowiki-write-back-preview">
      <p>
        Mapping version {found.mapping_version} for {found.schema_name}:
      </p>
      <table className="w-full table-fixed border-separate border-spacing-0">
        <thead className="text-muted-foreground text-left">
          <tr>
            {['In NeoWiki', 'Value', 'If it holds a value', 'If empty'].map((h) => (
              <th key={h} className="border-b px-1 py-0.5 font-medium">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {found.rows.map((row, i) => (
            <tr key={i}>
              <td className="truncate px-1 py-0.5" title={row.field}>
                {row.field}
              </td>
              <td className="truncate px-1 py-0.5 font-mono" title={row.value}>
                {row.value || '—'}
              </td>
              <td className="truncate px-1 py-0.5">{IF_SET_LABELS[row.if_set]}</td>
              <td className="truncate px-1 py-0.5">{IF_EMPTY_LABELS[row.if_empty]}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <PreviewResult preview={found} compact />
    </div>
  )
}

/** The result of the run tools: status line plus a button to open the run. */
export function RunBody({ data }: { data: Record<string, unknown> }) {
  const open = usePreview((s) => s.open)
  const runId = typeof data.run_id === 'string' ? data.run_id : null
  if (!runId) return null
  return (
    <Button
      size="xs"
      variant="outline"
      className="self-start"
      onClick={() => open({ kind: 'run', runId })}
    >
      <PlayIcon /> Open run
    </Button>
  )
}
