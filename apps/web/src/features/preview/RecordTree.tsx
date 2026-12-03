import { ChevronRightIcon, ExternalLinkIcon } from 'lucide-react'
import { createContext, useContext, useState } from 'react'

import { CellValue } from '@/features/preview/CellValue'
import { outcomeLabel } from '@/lib/neowiki'
import { isNode, LABEL, originOf, SEPARATOR, type TreeNode, visibleEntries } from '@/lib/tree'
import type { NeoWikiChange } from '@/lib/types'

/** The record's own link to NeoWiki (docs/PLAN.md M7.4), shown in the title, not as a field. */
export const RECORD_LINK = 'NeoWiki record'

interface TreeSettings {
  /** Where NeoWiki shows a Subject, with `{id}` for its ID. */
  subjectUrl?: string | null
  /** A write-back's changes by Subject and property, marked where they land. */
  changes: Map<string, NeoWikiChange>
}

const Settings = createContext<TreeSettings>({ changes: new Map() })

const changeKey = (subject: string | undefined, property: string) => `${subject ?? ''}|${property}`

/** One record as a tree (docs/PLAN.md M7.10): its own values, its parts with their fields, its
 *  links by name; a linked record read in full opens in place. With a write-back's `changes`
 *  (M7.11), each shows on the field it changes. */
export function RecordTree({
  record,
  subjectUrl,
  changes,
}: {
  record: TreeNode
  subjectUrl?: string | null
  changes?: NeoWikiChange[]
}) {
  const label = typeof record[LABEL] === 'string' ? record[LABEL] : null
  const link = typeof record[RECORD_LINK] === 'string' ? record[RECORD_LINK] : null
  const byField = new Map(
    (changes ?? [])
      .filter((c) => c.subject && c.property)
      .map((c) => [changeKey(c.subject ?? undefined, c.property ?? ''), c]),
  )
  return (
    <Settings.Provider value={{ subjectUrl, changes: byField }}>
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
        <Fields node={record} skip={[LABEL, RECORD_LINK]} />
      </article>
    </Settings.Provider>
  )
}

/** A Subject's fields, and the fields a change would give it that it has no value in yet. */
function Fields({ node, skip = [] }: { node: TreeNode; skip?: string[] }) {
  const { changes } = useContext(Settings)
  const subject = originOf(node)?.subject
  const entries = visibleEntries(node).filter(([key]) => !skip.includes(key))
  const present = new Set(entries.map(([key]) => key))
  const added = [...changes.values()]
    .filter((c) => c.subject && c.subject === subject && c.property && !present.has(c.property))
    .map((c): [string, unknown] => [c.property ?? '', undefined])
  const all = [...entries, ...added]
  if (all.length === 0) return <p className="text-muted-foreground">No values.</p>
  return (
    <dl className="grid grid-cols-[minmax(5rem,max-content)_minmax(0,1fr)] gap-x-3 gap-y-1">
      {all.map(([key, value]) => {
        const change = changes.get(changeKey(subject, key))
        return (
          <div key={key} className="contents">
            <dt className="text-muted-foreground pt-0.5">{key}</dt>
            <dd className="min-w-0 pt-0.5">
              {change ? <Changed change={change} /> : <Value value={value} />}
            </dd>
          </div>
        )
      })}
    </dl>
  )
}

function Value({ value }: { value: unknown }) {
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
              <LinkedRecord key={i} node={node} />
            ))}
          </div>
        )}
        {parts.map((node, i) => (
          <Part key={i} node={node} />
        ))}
      </div>
    )
  }
  if (isNode(value)) return <Part node={value} />
  return <CellValue value={value} />
}

/** A part of the record (a Name, an Identifier, a Birth): one value reads inline, several as
 *  fields of their own. */
function Part({ node }: { node: TreeNode }) {
  const { changes } = useContext(Settings)
  const entries = visibleEntries(node)
  const only = entries.length === 1 ? entries[0] : undefined
  if (only && !Array.isArray(only[1]) && !isNode(only[1])) {
    const change = changes.get(changeKey(originOf(node)?.subject, only[0]))
    return change ? <Changed change={change} /> : <CellValue value={only[1]} />
  }
  if (
    entries.length === 0 &&
    ![...changes.values()].some((c) => c.subject === originOf(node)?.subject)
  ) {
    const label = node[LABEL]
    return <span className="text-muted-foreground">{typeof label === 'string' ? label : '—'}</span>
  }
  return (
    <div className="border-l-2 py-0.5 pl-2" data-testid="record-part">
      <Fields node={node} />
    </div>
  )
}

/** A link to a record on another page: its name, where NeoWiki shows it, and its values when the
 *  import read it in full (folded until opened). */
function LinkedRecord({ node }: { node: TreeNode }) {
  const { subjectUrl } = useContext(Settings)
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
          <Fields node={node} skip={[LABEL]} />
        </div>
      )}
    </div>
  )
}

const WRITES = new Set([
  'write',
  'replace',
  'add',
  'remove',
  'written',
  'replaced',
  'added',
  'removed',
])

/** A field a write-back changes: what it has, what it gets, and what becomes of it. */
function Changed({ change }: { change: NeoWikiChange }) {
  const writes = WRITES.has(change.outcome)
  const before = change.before.join(SEPARATOR)
  const after = change.after.join(SEPARATOR)
  const tone = writes
    ? 'bg-emerald-50 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-100'
    : change.outcome === 'same'
      ? ''
      : change.outcome === 'different'
        ? 'bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-100'
        : 'bg-red-50 text-red-900 dark:bg-red-950 dark:text-red-100'
  return (
    <span
      className={`inline-flex flex-wrap items-baseline gap-1 rounded px-1 ${tone}`}
      title={change.reason || undefined}
      data-testid="record-change"
    >
      {writes && before && before !== after && (
        <span className="line-through opacity-60">
          <CellValue value={before} />
        </span>
      )}
      {writes ? (
        after ? (
          <CellValue value={after} />
        ) : null
      ) : (
        <CellValue value={before || after || null} />
      )}
      <span className="text-[10px] font-medium tracking-wide uppercase opacity-80">
        {outcomeLabel(change.outcome)}
      </span>
    </span>
  )
}
