/** NeoWiki in the browser (docs/PLAN.md 12h): labels and defaults for import and write-back. */

import { formatCount } from '@/lib/format'
import type {
  NeoWikiOrigin,
  NeoWikiOutcome,
  NeoWikiPreview,
  NeoWikiViolationCount,
} from '@/lib/types'

/** The property types a write-back can set (the server's WRITABLE_TYPES). */
export const WRITABLE_TYPES = ['url', 'text', 'select', 'date', 'number']

/** A QID in a url property such as Equivalent: the Wikidata entity's URI. */
export const ENTITY_TEMPLATE = 'http://www.wikidata.org/entity/{value}'

/** An output column whose name says it holds QIDs: "qid", "top_qid", "wikidata_QID". */
const QID_COLUMN = /qid/i

export const MAX_IMPORT = 5000

/** What a write-back would do, or did, with one record; in this order. */
export const OUTCOME_LABELS: Record<NeoWikiOutcome, string> = {
  write: 'to write',
  written: 'written',
  same: 'already so',
  different: 'holds another value',
  conflict: 'changed since the import',
  refused: 'refused',
  no_value: 'no value',
  missing: 'no NeoWiki record',
  failed: 'failed',
}

export function outcomeLabel(outcome: string): string {
  return OUTCOME_LABELS[outcome as NeoWikiOutcome] ?? outcome
}

/** "12 to write · 3 already so": the outcomes that occur, in a fixed order. */
export function countsText(counts: Record<string, number>): string {
  const known = Object.keys(OUTCOME_LABELS)
  const order = [...known, ...Object.keys(counts).filter((k) => !known.includes(k))]
  return order
    .filter((k) => (counts[k] ?? 0) > 0)
    .map((k) => `${(counts[k] ?? 0).toLocaleString()} ${outcomeLabel(k)}`)
    .join(' · ')
}

export interface WritableProperty {
  name: string
  type: string
}

/** The imported Schema's properties a write-back can set. */
export function writableProperties(origin: NeoWikiOrigin): WritableProperty[] {
  const definitions = origin.schema_definition?.propertyDefinitions ?? {}
  return Object.entries(definitions)
    .filter(([, d]) => WRITABLE_TYPES.includes(d.type))
    .map(([name, d]) => ({ name, type: d.type }))
}

/** The first url property (where reconciliation's URIs go), else the first one. */
export function defaultProperty(properties: WritableProperty[]): string {
  return (properties.find((p) => p.type === 'url') ?? properties[0])?.name ?? ''
}

/** Where the values come from: the first output column holding QIDs, else the first one. */
export function defaultColumn(outputColumns: string[]): string {
  return outputColumns.find((c) => QID_COLUMN.test(c)) ?? outputColumns[0] ?? ''
}

/** The column's value as it is, or a QID column's as a Wikidata URI in a url property. */
export function defaultTemplate(column: string, type: string): string {
  return type === 'url' && QID_COLUMN.test(column) ? ENTITY_TEMPLATE : '{value}'
}

/** Where a user makes the bot password the app signs in with. */
export function botPasswordsUrl(wiki: string): string {
  return `${wiki.replace(/\/+$/, '')}/index.php/Special:BotPasswords`
}

/** "Equivalent required (warning) in 20 records" */
export function violationText(v: NeoWikiViolationCount): string {
  const property = v.property ? `${v.property} ` : ''
  return `${property}${v.code} (${v.severity}) in ${formatCount(v.records, 'record')}`
}

/** The question before a write-back: it names the wiki, the Schema and the property. */
export function writeQuestion(preview: NeoWikiPreview, origin: NeoWikiOrigin): string {
  const n = preview.counts.write ?? 0
  return (
    `Write ${formatCount(n, 'value')} to NeoWiki at ${preview.wiki ?? origin.wiki}: ` +
    `Schema ${preview.schema_name ?? origin.schema}, property ${preview.property}? ` +
    'Each one is an edit under your NeoWiki account.'
  )
}

/** What an import read of the records its records link to, for the banner; nothing for a file
 *  imported before imports read them, or when there was nothing to read. */
export function linkedText(origin: NeoWikiOrigin): string | null {
  const follow = origin.follow
  if (!follow) return null
  const read = origin.linked?.read ?? 0
  const unreadable = origin.linked?.unreadable ?? 0
  const unused = origin.linked?.unused_paths ?? []
  const chosen = follow.filter((p) => p !== '*')
  const parts: string[] = []
  if (follow.length === 0) {
    parts.push('Linked records: their names only.')
  } else if (follow.includes('*')) {
    const also = chosen.length > 0 ? `, and ${chosen.join(', ')}` : ''
    if (read > 0 || also) {
      parts.push(
        `Linked records read in full, one step away${also}: ${formatCount(read, 'record')}.`,
      )
    }
  } else {
    parts.push(
      `Linked records read in full: ${chosen.join(', ')} (${formatCount(read, 'record')}).`,
    )
  }
  if (unreadable > 0) {
    const shows = unreadable === 1 ? 'shows its' : 'show their'
    parts.push(`${formatCount(unreadable, 'linked record')} could not be read and ${shows} ID.`)
  }
  if (unused.length > 0) parts.push(`No record links through ${unused.join(', ')}.`)
  return parts.length > 0 ? parts.join(' ') : null
}
