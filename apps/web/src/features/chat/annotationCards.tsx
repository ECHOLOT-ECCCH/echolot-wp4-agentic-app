import { formatCount } from '@/lib/format'
import { useAnnotationState } from '@/lib/queries'
import type { SetupRow } from '@/lib/types'
import { cn } from 'cn'

/** What the user approves when pages are read (docs/PLAN.md M10.3): the pages go to a model on
 *  OpenRouter with the user's own key, and the account is charged. */

function parseArgs(argsText?: string): Record<string, unknown> {
  try {
    const parsed: unknown = JSON.parse(argsText ?? '{}')
    return parsed && typeof parsed === 'object' ? (parsed as Record<string, unknown>) : {}
  } catch {
    return {} // still streaming
  }
}

interface ArgsProps {
  argsText?: string
  workspaceId: string
  awaitingDecision?: boolean
}

const SENT =
  'The page images go to OpenRouter, with your OpenRouter key, and your account there is charged.'

export function AnnotationSurveyArgs({ argsText, workspaceId }: ArgsProps) {
  const args = parseArgs(argsText)
  const state = useAnnotationState(workspaceId, null)
  const model = typeof args.model === 'string' && args.model ? args.model : state.data?.model
  return (
    <div className="flex flex-col gap-1 px-3 py-2 text-sm" data-testid="annotation-survey-args">
      <p className="font-medium">Look at up to 3 pages to see what they hold</p>
      <p className="text-muted-foreground text-xs">
        Read by {model ?? 'the default model'}. {SENT}
      </p>
    </div>
  )
}

const HOW: Record<NonNullable<SetupRow['state']>, string> = {
  chosen: 'you chose',
  asking: 'asking now',
  'to ask': 'to ask',
  'not needed': 'usual, not asked',
  usual: 'usual',
}

/** The setup as a table: each topic, what was chosen, and how it was settled. */
export function SetupTable({ rows }: { rows: SetupRow[] }) {
  return (
    <table className="w-full text-xs" data-testid="setup-table">
      <tbody>
        {rows.map((row) => (
          <tr
            key={row.what}
            className={cn('border-b last:border-0', row.state === 'asking' && 'bg-accent/60')}
            data-state={row.state}
          >
            <th className="text-muted-foreground py-1 pr-3 text-left align-top font-normal">
              {row.what}
            </th>
            <td className="py-1 align-top">
              {row.state === 'to ask' || row.state === 'asking' ? (
                <span className="text-muted-foreground">usual: {row.choice}</span>
              ) : (
                row.choice
              )}
              {row.why && <span className="text-muted-foreground block">{row.why}</span>}
            </td>
            {row.state && (
              <td
                className={cn(
                  'py-1 pl-2 text-right align-top whitespace-nowrap',
                  row.state === 'chosen' || row.state === 'asking'
                    ? 'font-medium'
                    : 'text-muted-foreground',
                )}
              >
                {HOW[row.state]}
              </td>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export function AnnotationAgreeArgs({ argsText, workspaceId }: ArgsProps) {
  const args = parseArgs(argsText)
  const version = typeof args.version === 'number' ? args.version : null
  const state = useAnnotationState(workspaceId, version)
  const setup = state.data?.setup
  const rows = setup?.questions?.rows ?? setup?.table
  return (
    <div className="flex flex-col gap-2 px-3 py-2 text-sm" data-testid="annotation-agree-args">
      {typeof args.purpose === 'string' && <p className="font-medium">{args.purpose}</p>}
      {rows ? (
        <SetupTable rows={rows} />
      ) : (
        <p className="text-muted-foreground text-xs">
          {state.isError ? 'This version of the setup was not found.' : 'Loading the setup…'}
        </p>
      )}
      <p className="text-muted-foreground text-xs">
        Agreeing setup version {version ?? '?'} also lets the agent read five pages with it as a
        preview. {SENT}
      </p>
    </div>
  )
}

export function AnnotationRunArgs({ argsText, workspaceId }: ArgsProps) {
  const args = parseArgs(argsText)
  const state = useAnnotationState(workspaceId, null)
  const data = state.data
  const done = data
    ? (data.counts.read ?? 0) + (data.counts.skipped ?? 0) + (data.counts.left ?? 0)
    : 0
  return (
    <div className="flex flex-col gap-1 px-3 py-2 text-sm" data-testid="annotation-run-args">
      {typeof args.purpose === 'string' && <p className="font-medium">{args.purpose}</p>}
      {data && (
        <p className="text-muted-foreground text-xs">
          Reads {formatCount(data.pages - done, 'page')} of {data.pages} with setup version{' '}
          {data.setup?.version ?? '?'}, by {data.model}; pages already read with it are not sent
          again. {SENT}
        </p>
      )}
    </div>
  )
}

export function AnnotationRetryArgs({ argsText }: ArgsProps) {
  const args = parseArgs(argsText)
  const pages = Array.isArray(args.pages) ? args.pages.length : 0
  return (
    <div className="flex flex-col gap-1 px-3 py-2 text-sm" data-testid="annotation-retry-args">
      <p className="font-medium">
        Read {pages ? formatCount(pages, 'page') : 'the pages that failed'} again
      </p>
      <p className="text-muted-foreground text-xs">{SENT}</p>
    </div>
  )
}
