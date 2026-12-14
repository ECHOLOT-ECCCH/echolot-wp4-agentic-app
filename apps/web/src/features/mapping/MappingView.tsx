import { PencilIcon, PlusIcon, SaveIcon, Trash2Icon } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { ApiError } from '@/lib/api'
import { formatDate } from '@/lib/format'
import {
  ENTITY_TEMPLATE,
  IF_EMPTY_LABELS,
  IF_SET_LABELS,
  linkedFields,
  linkText,
  mappableFields,
  partText,
  type MappableField,
} from '@/lib/neowiki'
import { useFiles, useMappings, useNeoWikiSchema, useSaveMapping } from '@/lib/queries'
import type { MappingRow, NeoWikiMapping } from '@/lib/types'
import { usePreview } from '@/lib/uiActions'

const field = 'bg-background h-7 rounded-md border px-1.5 text-xs'
const EMPTY_ROW: MappingRow = { field: '', value: '', if_set: 'keep', if_empty: 'skip' }

/** The workspace's mapping (docs/PLAN.md M7.11): where a write-back puts the run's values in
 *  NeoWiki, one row per field of the record. A version is read here, edited, and saved as a new
 *  one; the agent drafts and changes it too. */
export function MappingView({ workspaceId, version }: { workspaceId: string; version?: number }) {
  const mappings = useMappings(workspaceId)
  const open = usePreview((s) => s.open)
  const [editing, setEditing] = useState<{ from: number | null; schema: string } | null>(null)
  const latest = mappings.data?.[0]
  const shown = mappings.data?.find((m) => m.version === (version ?? latest?.version)) ?? null

  if (mappings.isPending) return <p className="text-muted-foreground p-3 text-sm">Loading…</p>
  if (mappings.isError) {
    return <p className="text-destructive p-3 text-sm">{mappings.error.message}</p>
  }
  if (editing) {
    return (
      <MappingEditor
        workspaceId={workspaceId}
        schema={editing.schema}
        from={editing.from === null ? null : (shown ?? null)}
        onDone={(saved) => {
          setEditing(null)
          if (saved) open({ kind: 'mapping', version: saved.version })
        }}
      />
    )
  }
  if (!shown) {
    return (
      <NoMapping
        workspaceId={workspaceId}
        onStart={(schema) => setEditing({ from: null, schema })}
      />
    )
  }
  return (
    <div className="flex h-full flex-col" data-testid="mapping-view">
      <div className="flex h-9 shrink-0 items-center gap-2 border-b px-3 text-xs">
        <span className="font-medium">Mapping</span>
        <select
          aria-label="Mapping version"
          className="bg-background h-6 rounded-md border px-1"
          value={shown.version}
          onChange={(e) => open({ kind: 'mapping', version: Number(e.target.value) })}
        >
          {(mappings.data ?? []).map((m) => (
            <option key={m.version} value={m.version}>
              v{m.version} · {m.author}
              {m.version === latest?.version ? ' · latest' : ''}
            </option>
          ))}
        </select>
        <span className="text-muted-foreground truncate" title={shown.note ?? ''}>
          Schema {shown.schema_name} · {formatDate(shown.created_at)}
          {shown.note ? ` · ${shown.note}` : ''}
        </span>
        <Button
          size="xs"
          variant="outline"
          className="ml-auto"
          onClick={() => setEditing({ from: shown.version, schema: shown.schema_name })}
        >
          <PencilIcon /> Edit
        </Button>
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-3">
        <p className="text-muted-foreground mb-2 text-xs">
          Where a write-back puts the run's values in the {shown.schema_name} records. The script
          works out the values; this says where they go.
        </p>
        <MappingTable rows={shown.rows} />
      </div>
    </div>
  )
}

function MappingTable({ rows }: { rows: MappingRow[] }) {
  const cell = 'border-b px-2 py-1.5 align-top'
  return (
    <table className="w-full border-separate border-spacing-0 text-xs">
      <thead className="text-muted-foreground text-left">
        <tr>
          {['In NeoWiki', 'Value', 'If it holds a value', 'If the value is empty'].map((h) => (
            <th key={h} className="border-b px-2 py-1 font-medium">
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row, i) => (
          <tr key={i}>
            <td className={`${cell} font-medium`}>{row.field}</td>
            <td className={`${cell} break-all`}>
              {row.fields ? (
                <span>{partText(row)}</span>
              ) : (
                <span className="font-mono">{row.value || '—'}</span>
              )}
              {(row.find_by || row.if_none || row.target) && (
                <span className="text-muted-foreground block">{linkText(row)}</span>
              )}
            </td>
            <td className={cell}>{IF_SET_LABELS[row.if_set]}</td>
            <td className={cell}>{IF_EMPTY_LABELS[row.if_empty]}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** No version yet: start one for a Schema the workspace has records of. */
function NoMapping({
  workspaceId,
  onStart,
}: {
  workspaceId: string
  onStart: (schema: string) => void
}) {
  const files = useFiles(workspaceId)
  const schemas = [
    ...new Set(
      (files.data ?? []).flatMap((f) => (f.meta.neowiki?.schema ? [f.meta.neowiki.schema] : [])),
    ),
  ]
  const [chosen, setChosen] = useState<string | null>(null)
  const schema = chosen ?? schemas[0] ?? ''
  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 p-8 text-center text-sm">
      <p className="font-medium">No mapping yet</p>
      <p className="text-muted-foreground max-w-sm">
        A mapping says where a write-back puts the run's values in NeoWiki, one row per field of the
        record. Ask the agent to draft one, or start one here.
      </p>
      {schemas.length === 0 ? (
        <p className="text-muted-foreground max-w-sm">Import records from NeoWiki first.</p>
      ) : (
        <div className="flex items-center gap-2">
          <select
            aria-label="Schema"
            className={field}
            value={schema}
            onChange={(e) => setChosen(e.target.value)}
          >
            {schemas.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
          <Button size="xs" onClick={() => onStart(schema)}>
            <PlusIcon /> Start a mapping
          </Button>
        </div>
      )}
    </div>
  )
}

/** The rows of a new version, from the one shown or from nothing. */
function MappingEditor({
  workspaceId,
  schema,
  from,
  onDone,
}: {
  workspaceId: string
  schema: string
  from: NeoWikiMapping | null
  onDone: (saved: NeoWikiMapping | null) => void
}) {
  const [rows, setRows] = useState<MappingRow[]>(() => (from ? from.rows : [EMPTY_ROW]))
  const [note, setNote] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const shape = useNeoWikiSchema(schema)
  const save = useSaveMapping(workspaceId)
  const fields = shape.data ? mappableFields(shape.data) : []

  function change(i: number, next: Partial<MappingRow>) {
    setRows((current) => current.map((row, j) => (j === i ? { ...row, ...next } : row)))
  }

  function submit() {
    setProblem(null)
    save.mutate(
      { schema_name: schema, rows, note: note.trim() || undefined },
      {
        onSuccess: (saved) => {
          toast.success(`Saved as version ${saved.version}`)
          onDone(saved)
        },
        onError: (error) => setProblem(error instanceof ApiError ? error.detail : error.message),
      },
    )
  }

  return (
    <div className="flex h-full flex-col" data-testid="mapping-editor">
      <div className="flex h-9 shrink-0 items-center gap-2 border-b px-3 text-xs">
        <span className="font-medium">
          Mapping for {schema}
          {from ? `, from version ${from.version}` : ''}
        </span>
        {shape.isError && (
          <span className="text-muted-foreground">
            (the Schema's fields could not be read: type them as paths)
          </span>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-3 text-xs">
        <div className="flex flex-col gap-2">
          {rows.map((row, i) => (
            <RowEditor
              key={i}
              index={i}
              row={row}
              fields={shape.isPending ? null : fields}
              linked={(name) => (shape.data ? linkedFields(shape.data, name) : [])}
              onChange={(next) => change(i, next)}
              onRemove={() => setRows((current) => current.filter((_, j) => j !== i))}
            />
          ))}
          <div>
            <Button size="xs" variant="outline" onClick={() => setRows([...rows, EMPTY_ROW])}>
              <PlusIcon /> Add a row
            </Button>
          </div>
          <p className="text-muted-foreground text-xs">
            In a value, {'{name}'} is one of the run's output columns or a field of the record, e.g.{' '}
            <code>{ENTITY_TEMPLATE}</code> for a QID the script accepted; anything else is written
            as it is.
          </p>
          {problem && <p className="text-destructive text-xs">{problem}</p>}
        </div>
      </div>
      <div className="flex h-10 shrink-0 items-center gap-2 border-t px-3 text-xs">
        <input
          aria-label="Version note"
          placeholder="What changed (optional)"
          value={note}
          onChange={(e) => setNote(e.target.value)}
          className="bg-background h-7 min-w-0 flex-1 rounded-md border px-2"
        />
        <Button size="xs" variant="ghost" onClick={() => onDone(null)}>
          Cancel
        </Button>
        <Button
          size="xs"
          disabled={save.isPending || rows.length === 0 || rows.some((r) => !r.field.trim())}
          onClick={submit}
        >
          <SaveIcon /> Save as new version
        </Button>
      </div>
    </div>
  )
}

function RowEditor({
  index,
  row,
  fields,
  linked,
  onChange,
  onRemove,
}: {
  index: number
  row: MappingRow
  /** The Schema's fields; null while they load; none when they cannot be read. */
  fields: MappableField[] | null
  /** A linked Schema's fields, to find and create its records by. */
  linked: (schema: string) => string[]
  onChange: (next: Partial<MappingRow>) => void
  onRemove: () => void
}) {
  const label = `Row ${index + 1}`
  const isPart = row.fields !== undefined
  // the field chosen: a whole part keeps "part:" in the list, as a part may share its name with
  // its one field (a Person's "Name")
  const chosen = isPart ? `part:${row.field}` : row.field
  const keyOf = (f: MappableField) => (f.type === 'part' ? `part:${f.path}` : f.path)
  const current = (fields ?? []).find((f) => keyOf(f) === chosen)
  const known = Boolean(current)
  const link = current?.links
  function choose(key: string) {
    const picked = (fields ?? []).find((f) => keyOf(f) === key)
    if (picked?.type === 'part') {
      onChange({ field: picked.path, value: '', fields: {}, match: [] })
    } else {
      onChange({ field: picked?.path ?? key, fields: undefined, match: undefined })
    }
  }
  return (
    <fieldset
      aria-label={label}
      className="grid grid-cols-[minmax(0,1fr)_minmax(0,2fr)] gap-x-2 gap-y-1 rounded-md border p-2"
    >
      {fields === null ? (
        <select aria-label={`${label}: field`} className={field} disabled value="">
          <option value="">loading the fields…</option>
        </select>
      ) : fields.length > 0 ? (
        <select
          aria-label={`${label}: field`}
          className={field}
          value={row.field ? chosen : ''}
          onChange={(e) => choose(e.target.value)}
        >
          <option value="" disabled>
            a field…
          </option>
          {!known && row.field && <option value={chosen}>{row.field}</option>}
          {fields.map((f) => (
            <option key={keyOf(f)} value={keyOf(f)}>
              {f.path} (
              {f.part ? 'a whole part' : f.links ? `link to ${f.links.join(', ')}` : f.type})
            </option>
          ))}
        </select>
      ) : (
        <input
          aria-label={`${label}: field`}
          placeholder="field, e.g. Equivalent"
          className={field}
          value={row.field}
          onChange={(e) => onChange({ field: e.target.value })}
        />
      )}
      {isPart ? (
        <span className="text-muted-foreground self-center">the part's fields:</span>
      ) : (
        <input
          aria-label={`${label}: value`}
          placeholder={ENTITY_TEMPLATE}
          className={`${field} font-mono`}
          value={row.value}
          onChange={(e) => onChange({ value: e.target.value })}
        />
      )}
      {isPart && current?.part && (
        <PartOptions label={label} row={row} part={current.part} onChange={onChange} />
      )}
      <div className="col-span-2 flex flex-wrap items-center gap-2">
        <label className="text-muted-foreground flex items-center gap-1">
          if it holds a value:
          <select
            aria-label={`${label}: if it holds a value`}
            className={field}
            value={row.if_set}
            onChange={(e) => onChange({ if_set: e.target.value as MappingRow['if_set'] })}
          >
            {Object.entries(IF_SET_LABELS).map(([value, text]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </select>
        </label>
        <label className="text-muted-foreground flex items-center gap-1">
          if the value is empty:
          <select
            aria-label={`${label}: if the value is empty`}
            className={field}
            value={row.if_empty}
            onChange={(e) => onChange({ if_empty: e.target.value as MappingRow['if_empty'] })}
          >
            {Object.entries(IF_EMPTY_LABELS).map(([value, text]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </select>
        </label>
        <Button
          size="icon-xs"
          variant="ghost"
          className="ml-auto"
          aria-label={`Remove row ${index + 1}`}
          onClick={onRemove}
        >
          <Trash2Icon />
        </Button>
      </div>
      {link && (
        <LinkOptions label={label} row={row} links={link} linked={linked} onChange={onChange} />
      )}
    </fieldset>
  )
}

/** A part's row: the part's fields, and those that pick the part the record has. */
function PartOptions({
  label,
  row,
  part,
  onChange,
}: {
  label: string
  row: MappingRow
  part: { name: string; type: string; links?: string[] }[]
  onChange: (next: Partial<MappingRow>) => void
}) {
  const values = row.fields ?? {}
  const match = row.match ?? []
  return (
    <div
      className="col-span-2 grid grid-cols-[max-content_minmax(0,1fr)_max-content] items-center gap-x-2 gap-y-1"
      data-testid="part-options"
    >
      {part.map((f) => (
        <label key={f.name} className="contents">
          <span className="text-muted-foreground">{f.name}</span>
          <input
            aria-label={`${label}: ${f.name}`}
            className={`${field} font-mono`}
            placeholder={f.links ? `the name of a ${f.links.join(' or ')} record` : '{column}'}
            value={values[f.name] ?? ''}
            onChange={(e) => {
              const next = { ...values, [f.name]: e.target.value }
              if (!e.target.value) delete next[f.name]
              onChange({ fields: next, match: match.filter((m) => m in next) })
            }}
          />
          <span className="text-muted-foreground flex items-center gap-1">
            <input
              type="checkbox"
              aria-label={`${label}: pick the part by ${f.name}`}
              disabled={!values[f.name]}
              checked={match.includes(f.name)}
              onChange={(e) =>
                onChange({
                  match: e.target.checked ? [...match, f.name] : match.filter((m) => m !== f.name),
                })
              }
            />
            picks the part
          </span>
        </label>
      ))}
    </div>
  )
}

/** A link's row: which linked Schema, how its record is found, and what a missing one is
 *  created with. */
function LinkOptions({
  label,
  row,
  links,
  linked,
  onChange,
}: {
  label: string
  row: MappingRow
  links: string[]
  linked: (schema: string) => string[]
  onChange: (next: Partial<MappingRow>) => void
}) {
  const schema = row.target ?? links[0] ?? ''
  const fields = linked(schema)
  const create = row.create ?? {}
  return (
    <div className="col-span-2 flex flex-col gap-1 border-t pt-1" data-testid="link-options">
      <div className="flex flex-wrap items-center gap-2">
        {links.length > 1 && (
          <label className="text-muted-foreground flex items-center gap-1">
            records of:
            <select
              aria-label={`${label}: linked Schema`}
              className={field}
              value={schema}
              onChange={(e) => onChange({ target: e.target.value })}
            >
              {links.map((l) => (
                <option key={l} value={l}>
                  {l}
                </option>
              ))}
            </select>
          </label>
        )}
        <label className="text-muted-foreground flex items-center gap-1">
          the value is the {schema} record's:
          <select
            aria-label={`${label}: find by`}
            className={field}
            value={row.find_by ?? 'Label'}
            onChange={(e) => onChange({ find_by: e.target.value })}
          >
            <option value="Label">name</option>
            {fields.map((f) => (
              <option key={f} value={f}>
                {f}
              </option>
            ))}
          </select>
        </label>
        <label className="text-muted-foreground flex items-center gap-1">
          if there is none:
          <select
            aria-label={`${label}: if there is none`}
            className={field}
            value={row.if_none ?? 'skip'}
            onChange={(e) => onChange({ if_none: e.target.value as 'skip' | 'create' })}
          >
            <option value="skip">leave the field alone</option>
            <option value="create">create the record</option>
          </select>
        </label>
      </div>
      {row.if_none === 'create' && (
        <div className="grid grid-cols-[max-content_minmax(0,1fr)] items-center gap-x-2 gap-y-1">
          {['Label', ...fields].map((f) => (
            <label key={f} className="contents">
              <span className="text-muted-foreground">new {f === 'Label' ? 'name' : f}</span>
              <input
                aria-label={`${label}: new ${f}`}
                className={`${field} font-mono`}
                placeholder={f === 'Label' ? '{name}' : ''}
                value={create[f] ?? ''}
                onChange={(e) => {
                  const next = { ...create, [f]: e.target.value }
                  if (!e.target.value) delete next[f]
                  onChange({ create: next })
                }}
              />
            </label>
          ))}
        </div>
      )}
    </div>
  )
}
