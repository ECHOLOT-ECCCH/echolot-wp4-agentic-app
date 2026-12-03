/** NeoWiki in the browser (docs/PLAN.md 12h): labels and defaults for import and write-back. */

import { formatCount } from '@/lib/format'
import type {
  MappingRow,
  NeoWikiOrigin,
  NeoWikiOutcome,
  NeoWikiPreview,
  NeoWikiSchemaShape,
  NeoWikiShapeProperty,
  NeoWikiViolationCount,
} from '@/lib/types'

/** A QID in a url property such as Equivalent: the Wikidata entity's URI, from the run's `qid`. */
export const ENTITY_TEMPLATE = 'http://www.wikidata.org/entity/{qid}'

export const MAX_IMPORT = 5000

/** What a change to one field would do, or did; in this order. */
export const OUTCOME_LABELS: Record<NeoWikiOutcome, string> = {
  write: 'to write',
  replace: 'to replace',
  add: 'to add',
  remove: 'to remove',
  written: 'written',
  replaced: 'replaced',
  added: 'added',
  removed: 'removed',
  same: 'already so',
  different: 'holding another value, kept',
  no_value: 'no value',
  missing: 'not in the record',
  conflict: 'changed since the import',
  refused: 'refused',
  failed: 'failed',
}

/** The outcomes that would write. */
export const PENDING_OUTCOMES = ['write', 'replace', 'add', 'remove']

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

/** How many changes a preview would write. */
export function pendingCount(counts: Record<string, number>): number {
  return PENDING_OUTCOMES.reduce((sum, k) => sum + (counts[k] ?? 0), 0)
}

export const IF_SET_LABELS: Record<MappingRow['if_set'], string> = {
  keep: 'keep what NeoWiki has',
  replace: 'replace it',
  add: 'add to it',
}

export const IF_EMPTY_LABELS: Record<MappingRow['if_empty'], string> = {
  skip: 'leave the field alone',
  remove: 'remove what it holds',
}

export interface MappableField {
  path: string
  type: string
  multiple: boolean
}

/** The fields of a Schema's records a mapping can write values to: the record's own and its
 *  parts' (a Person's "Name" is its Name part's name), by path. */
export function mappableFields(shape: NeoWikiSchemaShape): MappableField[] {
  const found: MappableField[] = []
  const walk = (properties: NeoWikiShapeProperty[]) => {
    for (const p of properties) {
      if (p.type !== 'relation') {
        found.push({ path: p.column ?? p.name, type: p.type, multiple: Boolean(p.multiple) })
      } else if (p.fields) {
        walk(p.fields)
      }
    }
  }
  walk(shape.properties)
  return found.filter((f, i) => found.findIndex((g) => g.path === f.path) === i)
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

/** The question before a write-back: the wiki, the mapping's version and what it would do. */
export function writeQuestion(preview: NeoWikiPreview, origin: NeoWikiOrigin): string {
  return (
    `Write to NeoWiki at ${preview.wiki ?? origin.wiki} by mapping version ` +
    `${preview.mapping_version}: ${countsText(preview.counts)}? ` +
    'Each change is an edit under your NeoWiki account.'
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
