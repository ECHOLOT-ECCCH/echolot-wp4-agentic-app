/** Records that hold records (docs/PLAN.md M7.10): a NeoWiki record with its parts and links, or
 *  any JSON record with objects inside. The same rules as the server's `echolot_app.tree`:
 *  - a nested object's `Label` is the value of its own path (a link shows as the linked record's
 *    label, its fields follow under the link's path: "Gender", "Gender · URL");
 *  - a field named like the object holding it does not repeat ("Name", not "Name · Name");
 *  - keys starting with `_` (`_neowiki`) are bookkeeping and have no path. */

export const PATH = ' · '
export const LABEL = 'Label'
export const SEPARATOR = '; '

export type TreeNode = Record<string, unknown>

/** Which NeoWiki Subject a nested record is (`_neowiki`): a part of the record, or a link. */
export interface NeoWikiNodeOrigin {
  subject?: string
  schema?: string
  link?: boolean
  unreadable?: boolean
  statements?: Record<string, unknown>
}

export function isNode(value: unknown): value is TreeNode {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export function isBookkeeping(key: string): boolean {
  return key.startsWith('_')
}

export function isEmpty(value: unknown): boolean {
  if (value === null || value === undefined || value === '') return true
  if (Array.isArray(value)) return value.every(isEmpty)
  if (isNode(value)) return visibleEntries(value).length === 0
  return false
}

/** A node's fields as a person reads them: no bookkeeping, nothing empty. */
export function visibleEntries(node: TreeNode): [string, unknown][] {
  return Object.entries(node).filter(([key, value]) => !isBookkeeping(key) && !isEmpty(value))
}

/** Where the bookkeeping of a NeoWiki import sits in each nested record. */
export const ORIGIN = '_neowiki'

export function originOf(node: TreeNode): NeoWikiNodeOrigin | null {
  const origin = node[ORIGIN]
  return isNode(origin) ? (origin as NeoWikiNodeOrigin) : null
}

function text(value: unknown): string {
  return typeof value === 'string' ? value : JSON.stringify(value)
}

/** The record's values by path, as text, in the order they appear. */
export function flatten(record: TreeNode): Map<string, string[]> {
  const out = new Map<string, string[]>()
  walk(record, [], out)
  return out
}

function walk(node: TreeNode, prefix: string[], out: Map<string, string[]>) {
  for (const [key, value] of Object.entries(node)) {
    if (isBookkeeping(key)) continue
    const last = prefix[prefix.length - 1]
    const path = prefix.length > 0 && (key === LABEL || key === last) ? prefix : [...prefix, key]
    put(value, path, out)
  }
}

function put(value: unknown, path: string[], out: Map<string, string[]>) {
  if (value === null || value === undefined || value === '') return
  if (Array.isArray(value)) {
    for (const item of value) put(item, path, out)
  } else if (isNode(value)) {
    walk(value, path, out)
  } else {
    const key = path.join(PATH)
    out.set(key, [...(out.get(key) ?? []), text(value)])
  }
}

/** One path's values in one text, as a table cell shows them; null when there are none. */
export function pathText(record: TreeNode, path: string): string | null {
  const values = flatten(record).get(path)
  return values && values.length > 0 ? values.join(SEPARATOR) : null
}

/** The record's own label, when it has one. */
export function labelColumn(paths: string[]): string | null {
  return paths.find((p) => p === LABEL || p.startsWith(`${LABEL} (`)) ?? null
}

/** The fields a list of nested records shows: the label, then the chosen ones, or the first few
 *  when none were chosen (the server's `tree.list_columns`). */
export function listColumns(paths: string[], chosen: string[] | undefined): string[] {
  const label = labelColumn(paths)
  const rest = (chosen ?? paths.filter((p) => p !== label).slice(0, 3)).filter((p) => p !== label)
  return label ? [label, ...rest] : rest
}
