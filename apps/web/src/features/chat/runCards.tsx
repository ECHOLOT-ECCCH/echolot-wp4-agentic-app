import { PlayIcon } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { CellValue } from '@/features/preview/CellValue'
import { cellTitle } from '@/lib/cells'
import { formatCount } from '@/lib/format'
import { countsText, outcomeLabel } from '@/lib/neowiki'
import { useFiles, useNeoWiki, useNeoWikiPreviewOf, useScripts } from '@/lib/queries'
import { usePreview } from '@/lib/uiActions'

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const EXAMPLES = 5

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

/** What the user approves for neowiki_write_back: the purpose, the wiki, where the values come
 *  from, and, while the card waits for the decision, what the write would do with each record. */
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
  const property = typeof args.property === 'string' ? args.property : ''
  const template = typeof args.template === 'string' ? args.template : '{value}'
  const url = neowiki.data?.url
  const from =
    args.source === 'column'
      ? `the output column ${typeof args.column === 'string' ? args.column : '(none named)'}`
      : "the reviewer's decision"
  // the tool's own arguments: the server checks them as the tool will
  const mapping = {
    property: args.property,
    source: args.source,
    column: args.column,
    template: args.template,
    replace: args.replace,
  }
  return (
    <div className="flex flex-col gap-1 px-3 py-2 text-sm" data-testid="neowiki-write-back-args">
      {typeof args.purpose === 'string' && <p className="font-medium">{args.purpose}</p>}
      <p className="text-muted-foreground text-xs">
        Writes {property || 'a property'} to NeoWiki{url ? ` at ${url}` : ''}: one edit per record,
        under your account.
      </p>
      <p className="text-muted-foreground text-xs">
        The value: {from}, as <code>{template}</code>.
        {args.replace === true && ' It replaces values NeoWiki already has.'}
      </p>
      {awaitingDecision &&
        (UUID_RE.test(runId) && property ? (
          <WriteBackPreview workspaceId={workspaceId} runId={runId} mapping={mapping} />
        ) : (
          <p className="text-muted-foreground text-xs">
            No preview: the call names no valid run or property.
          </p>
        ))}
    </div>
  )
}

/** What the write would do, as of the import; the decision stays with the user either way. */
function WriteBackPreview({
  workspaceId,
  runId,
  mapping,
}: {
  workspaceId: string
  runId: string
  mapping: Record<string, unknown>
}) {
  const preview = useNeoWikiPreviewOf(workspaceId, runId, mapping)
  if (preview.isPending) {
    return <p className="text-muted-foreground text-xs">Checking what it would write…</p>
  }
  if (preview.isError) {
    return (
      <div className="flex flex-col gap-1 text-xs">
        <p className="text-destructive">No preview: {preview.error.message}</p>
        <p className="text-muted-foreground">
          You can still decide: the write checks every record in NeoWiki again.
        </p>
      </div>
    )
  }
  const found = preview.data
  const cell = 'truncate px-1 py-0.5'
  return (
    <div className="flex flex-col gap-1 text-xs" data-testid="neowiki-write-back-preview">
      <p>
        Schema {found.schema_name ?? '?'}, property {found.property} ({found.property_type}):{' '}
        {formatCount(found.total, 'record')}: {countsText(found.counts) || 'nothing to do'}.
      </p>
      <p className="text-muted-foreground">
        As of the import; the write checks every record in NeoWiki again.
      </p>
      {found.examples.length > 0 && (
        <table className="w-full table-fixed border-separate border-spacing-0">
          <thead className="text-muted-foreground text-left">
            <tr>
              {['title', 'value', 'outcome', 'reason'].map((h) => (
                <th key={h} className="border-b px-1 py-0.5 font-medium">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {found.examples.slice(0, EXAMPLES).map((example) => (
              <tr key={example.row}>
                <td className={cell} title={example.title ?? ''}>
                  {example.title ?? `row ${example.row}`}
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
