import { useState } from 'react'

import { formatCount } from '@/lib/format'
import { useAnnotationState } from '@/lib/queries'
import type { SetupRow } from '@/lib/types'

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

/** The setup as a table: each question and what was chosen. */
export function SetupTable({ rows }: { rows: SetupRow[] }) {
  return (
    <table className="w-full text-xs" data-testid="setup-table">
      <tbody>
        {rows.map((row) => (
          <tr key={row.what} className="border-b last:border-0">
            <th className="text-muted-foreground py-1 pr-3 text-left align-top font-normal">
              {row.what}
            </th>
            <td className="py-1 align-top">{row.choice}</td>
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
  const [shown, setShown] = useState(false)
  const rows = state.data?.setup?.table
  return (
    <div className="flex flex-col gap-2 px-3 py-2 text-sm" data-testid="annotation-agree-args">
      {typeof args.purpose === 'string' && <p className="font-medium">{args.purpose}</p>}
      <p className="text-muted-foreground text-xs">
        Read the pages as set out above (setup version {version ?? '?'}). Agreeing first tries it on
        five pages, so you can look at the result before every page is read. {SENT}
      </p>
      {state.isError ? (
        <p className="text-muted-foreground text-xs">This version of the setup was not found.</p>
      ) : (
        rows && (
          <div>
            <button
              type="button"
              className="text-muted-foreground text-xs underline"
              onClick={() => setShown((v) => !v)}
            >
              {shown ? 'Hide the setup' : 'Show the setup'}
            </button>
            {shown && <SetupTable rows={rows} />}
          </div>
        )
      )}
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
