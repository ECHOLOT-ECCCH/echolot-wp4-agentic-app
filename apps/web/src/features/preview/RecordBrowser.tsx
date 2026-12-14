import { Columns3Icon } from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { CellValue } from '@/features/preview/CellValue'
import { NeoWikiBanner } from '@/features/preview/NeoWikiBanner'
import { RecordTree, RECORD_LINK } from '@/features/preview/RecordTree'
import { Pager } from '@/features/preview/RecordsTable'
import { ApiError } from '@/lib/api'
import { PAGE_SIZE, pageStart } from '@/lib/paging'
import { useRecords, useSetListColumns } from '@/lib/queries'
import { labelColumn, listColumns, pathText } from '@/lib/tree'
import type { FileRecord } from '@/lib/types'
import { usePreview } from '@/lib/uiActions'

/** A file of nested records (docs/PLAN.md M7.10): the records listed with their label and the
 *  chosen fields, the selected one as a tree below. */
export function RecordBrowser({
  workspaceId,
  file,
  row,
}: {
  workspaceId: string
  file: FileRecord
  row?: number
}) {
  const openFile = usePreview((s) => s.openFile)
  const [paging, setPaging] = useState({ row, offset: row === undefined ? 0 : pageStart(row) })
  // a row opened by the agent (or a click) brings its page into view
  if (paging.row !== row) {
    setPaging({ row, offset: row === undefined ? paging.offset : pageStart(row) })
  }
  const offset = paging.offset
  const page = useRecords(workspaceId, file.id, offset, PAGE_SIZE)
  const records = page.data?.records
  const paths = file.meta.paths ?? []
  const columns = listColumns(paths, file.meta.list_columns)
  const selected = records?.find((r) => r.row === row)

  useEffect(() => {
    if (row === undefined || !records) return
    document.querySelector(`[data-row="${row}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [row, records])

  return (
    <div className="flex h-full flex-col">
      {file.meta.neowiki && <NeoWikiBanner origin={file.meta.neowiki} />}
      <div className="flex h-8 shrink-0 items-center gap-2 border-b px-3">
        <Pager
          offset={offset}
          total={page.data?.total ?? 0}
          onOffset={(next) => setPaging((p) => ({ ...p, offset: next }))}
        />
        {page.isFetching && <span className="text-muted-foreground text-xs">loading…</span>}
        <ColumnsPicker workspaceId={workspaceId} file={file} paths={paths} shown={columns} />
      </div>
      <div className="min-h-0 basis-2/5 overflow-auto border-b">
        {page.isError ? (
          <p className="text-destructive p-3 text-sm">{page.error.message}</p>
        ) : (
          <table className="w-max min-w-full border-separate border-spacing-0 text-xs">
            <thead className="bg-background sticky top-0 z-10">
              <tr>
                <th className="text-muted-foreground border-b px-2 py-1.5 text-right font-medium">
                  #
                </th>
                {columns.map((column) => (
                  <th key={column} className="border-b px-2 py-1.5 text-left font-medium">
                    {column}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {(records ?? []).map(({ row: r, record }) => (
                <tr
                  key={r}
                  data-row={r}
                  aria-selected={r === row}
                  onClick={() => openFile(file.id, r)}
                  className={`cursor-default ${r === row ? 'bg-accent' : 'hover:bg-accent/50'}`}
                >
                  <td className="text-muted-foreground border-b px-2 py-1 text-right tabular-nums">
                    {r}
                  </td>
                  {columns.map((column) => {
                    const value = pathText(record, column)
                    return (
                      <td
                        key={column}
                        className="max-w-72 truncate border-b px-2 py-1"
                        title={value ?? ''}
                      >
                        <CellValue value={value} />
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-auto">
        {selected ? (
          <RecordTree record={selected.record} subjectUrl={file.meta.neowiki?.subject_url} />
        ) : (
          <p className="text-muted-foreground p-3 text-xs">
            {row !== undefined && page.isFetching
              ? 'Loading the record…'
              : 'Pick a record above to see it whole.'}
          </p>
        )}
      </div>
    </div>
  )
}

/** Which fields the list shows after the label; stored with the file, for the agent too. */
function ColumnsPicker({
  workspaceId,
  file,
  paths,
  shown,
}: {
  workspaceId: string
  file: FileRecord
  paths: string[]
  shown: string[]
}) {
  const save = useSetListColumns(workspaceId, file.id)
  const label = labelColumn(paths)
  const choices = paths.filter((p) => p !== label && p !== RECORD_LINK)
  const chosen = shown.filter((p) => p !== label)

  function toggle(path: string, on: boolean) {
    const next = on ? [...chosen, path] : chosen.filter((p) => p !== path)
    save.mutate(
      choices.filter((p) => next.includes(p)),
      {
        onError: (error) => toast.error(error instanceof ApiError ? error.detail : error.message),
      },
    )
  }

  if (choices.length === 0) return null
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        render={<Button variant="ghost" size="xs" className="ml-auto" disabled={save.isPending} />}
      >
        <Columns3Icon /> Fields
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="max-h-80 w-72 overflow-y-auto">
        <DropdownMenuGroup>
          <DropdownMenuLabel>Shown in the list</DropdownMenuLabel>
          {choices.map((path) => (
            <DropdownMenuCheckboxItem
              key={path}
              checked={chosen.includes(path)}
              onCheckedChange={(on) => toggle(path, on)}
              closeOnClick={false}
            >
              {path}
            </DropdownMenuCheckboxItem>
          ))}
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
