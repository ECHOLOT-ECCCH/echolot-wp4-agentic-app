import { ChevronRightIcon, ExternalLinkIcon } from 'lucide-react'
import { useState } from 'react'

import { CellValue } from '@/features/preview/CellValue'
import { isNode, LABEL, originOf, SEPARATOR, type TreeNode, visibleEntries } from '@/lib/tree'

/** The record's own link to NeoWiki (docs/PLAN.md M7.4), shown in the title, not as a field. */
export const RECORD_LINK = 'NeoWiki record'

/** One record as a tree (docs/PLAN.md M7.10): its own values, its parts with their fields, its
 *  links by name; a linked record read in full opens in place. `subjectUrl` is where NeoWiki
 *  shows a Subject, with `{id}` for its ID. */
export function RecordTree({
  record,
  subjectUrl,
}: {
  record: TreeNode
  subjectUrl?: string | null
}) {
  const label = typeof record[LABEL] === 'string' ? record[LABEL] : null
  const link = typeof record[RECORD_LINK] === 'string' ? record[RECORD_LINK] : null
  const fields = visibleEntries(record).filter(([key]) => key !== LABEL && key !== RECORD_LINK)
  return (
    <article className="flex flex-col gap-2 p-3 text-xs" data-testid="record-tree">
      <header className="flex items-baseline gap-2">
        <h2 className="text-sm font-semibold">{label || 'Record'}</h2>
        {link && (
          <a
            href={link}
            target="_blank"
            rel="noreferrer"
            className="text-muted-foreground ml-auto inline-flex items-center gap-1 hover:underline"
          >
            NeoWiki record <ExternalLinkIcon className="size-3" />
          </a>
        )}
      </header>
      {fields.length === 0 ? (
        <p className="text-muted-foreground">No values.</p>
      ) : (
        <Fields entries={fields} subjectUrl={subjectUrl} />
      )}
    </article>
  )
}

function Fields({
  entries,
  subjectUrl,
}: {
  entries: [string, unknown][]
  subjectUrl?: string | null
}) {
  return (
    <dl className="grid grid-cols-[minmax(5rem,max-content)_minmax(0,1fr)] gap-x-3 gap-y-1">
      {entries.map(([key, value]) => (
        <div key={key} className="contents">
          <dt className="text-muted-foreground pt-0.5">{key}</dt>
          <dd className="min-w-0 pt-0.5">
            <Value value={value} subjectUrl={subjectUrl} />
          </dd>
        </div>
      ))}
    </dl>
  )
}

function Value({ value, subjectUrl }: { value: unknown; subjectUrl?: string | null }) {
  if (Array.isArray(value)) {
    const nodes = value.filter(isNode)
    if (nodes.length === 0) return <>{value.map((v) => String(v)).join(SEPARATOR)}</>
    const links = nodes.filter((n) => originOf(n)?.link)
    const parts = nodes.filter((n) => !originOf(n)?.link)
    return (
      <div className="flex flex-col gap-1">
        {links.length > 0 && (
          <div className="flex flex-wrap items-start gap-1">
            {links.map((node, i) => (
              <LinkedRecord key={i} node={node} subjectUrl={subjectUrl} />
            ))}
          </div>
        )}
        {parts.map((node, i) => (
          <Part key={i} node={node} subjectUrl={subjectUrl} />
        ))}
      </div>
    )
  }
  if (isNode(value)) return <Part node={value} subjectUrl={subjectUrl} />
  return <CellValue value={value} />
}

/** A part of the record (a Name, an Identifier, a Birth): one value reads inline, several as
 *  fields of their own. */
function Part({ node, subjectUrl }: { node: TreeNode; subjectUrl?: string | null }) {
  const entries = visibleEntries(node)
  const only = entries.length === 1 ? entries[0] : undefined
  if (only && !Array.isArray(only[1]) && !isNode(only[1])) return <CellValue value={only[1]} />
  if (entries.length === 0) {
    const label = node[LABEL]
    return <span className="text-muted-foreground">{typeof label === 'string' ? label : '—'}</span>
  }
  return (
    <div className="border-l-2 py-0.5 pl-2" data-testid="record-part">
      <Fields entries={entries} subjectUrl={subjectUrl} />
    </div>
  )
}

/** A link to a record on another page: its name, where NeoWiki shows it, and its values when the
 *  import read it in full (folded until opened). */
function LinkedRecord({ node, subjectUrl }: { node: TreeNode; subjectUrl?: string | null }) {
  const [open, setOpen] = useState(false)
  const origin = originOf(node)
  const label = typeof node[LABEL] === 'string' ? node[LABEL] : (origin?.subject ?? '?')
  const fields = visibleEntries(node).filter(([key]) => key !== LABEL)
  const href = subjectUrl && origin?.subject ? subjectUrl.replace('{id}', origin.subject) : null
  return (
    <div className="flex flex-col" data-testid="record-link">
      <span
        className={`bg-muted inline-flex items-center gap-1 self-start rounded px-1.5 py-0.5 ${
          origin?.unreadable ? 'text-muted-foreground' : ''
        }`}
        title={origin?.unreadable ? 'NeoWiki would not give this record' : origin?.schema}
      >
        {fields.length > 0 ? (
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
            className="inline-flex items-center gap-0.5 hover:underline"
          >
            <ChevronRightIcon
              className={`size-3 transition-transform ${open ? 'rotate-90' : ''}`}
            />
            {label}
          </button>
        ) : (
          <span>{label}</span>
        )}
        {href && (
          <a
            href={href}
            target="_blank"
            rel="noreferrer"
            aria-label={`${label} in NeoWiki`}
            className="text-muted-foreground hover:text-foreground"
          >
            <ExternalLinkIcon className="size-3" />
          </a>
        )}
      </span>
      {open && fields.length > 0 && (
        <div className="mt-1 border-l-2 border-dashed py-0.5 pl-2">
          <Fields entries={fields} subjectUrl={subjectUrl} />
        </div>
      )}
    </div>
  )
}
