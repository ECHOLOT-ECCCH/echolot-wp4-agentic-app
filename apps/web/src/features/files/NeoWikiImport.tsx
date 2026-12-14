import { Link } from '@tanstack/react-router'
import { DatabaseIcon, LoaderCircleIcon } from 'lucide-react'
import { useRef, useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { formatCount } from '@/lib/format'
import { MAX_IMPORT } from '@/lib/neowiki'
import { useImportFromNeoWiki, useNeoWiki, useNeoWikiSchemas } from '@/lib/queries'
import type { NeoWikiImportRequest } from '@/lib/types'
import { usePreview } from '@/lib/uiActions'

const DEFAULT_LIMIT = 1000

/** "From NeoWiki" next to the upload: a Schema's records as a new input file (PLAN M7.4).
 *  Shown only when the server has a NeoWiki. */
export function NeoWikiImport({ workspaceId }: { workspaceId: string }) {
  const status = useNeoWiki()
  const [open, setOpen] = useState(false)
  // whether the dialog is open when an import ends: it shows a refusal, else a toast does
  const openNow = useRef(false)
  // here rather than in the dialog: an import goes on, and opens its file, if the dialog closes
  const importer = useImportFromNeoWiki(workspaceId)
  const openFile = usePreview((s) => s.openFile)

  if (!status.data?.enabled) return null

  function changeOpen(next: boolean) {
    openNow.current = next
    setOpen(next)
    if (next && importer.isError) importer.reset() // a new try starts without the old error
  }

  function start(request: NeoWikiImportRequest) {
    importer.mutate(request, {
      onSuccess: (file) => {
        changeOpen(false)
        const count = file.meta.neowiki?.count ?? file.meta.record_count ?? 0
        toast.success(`${formatCount(count, 'record')} from NeoWiki in ${file.name}`)
        openFile(file.id)
      },
      onError: (error) => {
        if (!openNow.current) toast.error(`From NeoWiki: ${error.message}`)
      },
    })
  }

  return (
    <Dialog open={open} onOpenChange={changeOpen}>
      <DialogTrigger render={<Button variant="outline" size="xs" className="self-start" />}>
        <DatabaseIcon /> From NeoWiki
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Import from NeoWiki</DialogTitle>
          <DialogDescription>
            The records of one Schema, read from {status.data.url} with your account, become a new
            input file.
          </DialogDescription>
        </DialogHeader>
        {status.data.account ? (
          <ImportForm
            pending={importer.isPending ? (importer.variables ?? null) : null}
            problem={importer.isError ? importer.error.message : null}
            onImport={start}
          />
        ) : (
          <p className="text-sm">
            Add your NeoWiki bot password in{' '}
            <Link to="/settings" className="underline">
              Settings → Keys
            </Link>{' '}
            first.
          </p>
        )}
      </DialogContent>
    </Dialog>
  )
}

function ImportForm({
  pending,
  problem,
  onImport,
}: {
  /** The import under way, if any. */
  pending: NeoWikiImportRequest | null
  problem: string | null
  onImport: (request: NeoWikiImportRequest) => void
}) {
  const busy = pending !== null
  const schemas = useNeoWikiSchemas()
  const [schema, setSchema] = useState('')
  const [limit, setLimit] = useState(String(DEFAULT_LIMIT))
  const [linked, setLinked] = useState<'read' | 'names'>('read')
  const n = Number(limit)
  const validLimit = Number.isInteger(n) && n >= 1 && n <= MAX_IMPORT

  function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!schema || !validLimit) return
    // without follow the server reads every link one step away
    onImport({ schema_name: schema, limit: n, ...(linked === 'names' ? { follow: [] } : {}) })
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <Label htmlFor="neowiki-schema">Schema</Label>
        {schemas.isError ? (
          <p className="text-destructive text-sm">{schemas.error.message}</p>
        ) : (
          <select
            id="neowiki-schema"
            className="bg-background h-8 rounded-lg border px-2"
            value={schema}
            disabled={busy || !schemas.data}
            onChange={(e) => setSchema(e.target.value)}
          >
            <option value="">{schemas.data ? 'Choose a Schema' : 'Loading the Schemas…'}</option>
            {schemas.data?.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        )}
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="neowiki-limit">How many</Label>
        <Input
          id="neowiki-limit"
          type="number"
          min={1}
          max={MAX_IMPORT}
          value={limit}
          disabled={busy}
          onChange={(e) => setLimit(e.target.value)}
        />
        <p className="text-muted-foreground text-xs">
          The newest first, at most {MAX_IMPORT.toLocaleString()}.
        </p>
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="neowiki-linked">Linked records</Label>
        <select
          id="neowiki-linked"
          className="bg-background h-8 rounded-lg border px-2"
          value={linked}
          disabled={busy}
          onChange={(e) => setLinked(e.target.value as 'read' | 'names')}
        >
          <option value="read">Read them too, one step away</option>
          <option value="names">Only their names</option>
        </select>
        <p className="text-muted-foreground text-xs">
          The records each record links to, such as its gender or birthplace, with their own values.
          In the chat, the agent can choose which links to read, or go further.
        </p>
      </div>
      {pending && (
        <p className="text-muted-foreground flex items-center gap-2 text-sm">
          <LoaderCircleIcon className="size-4 shrink-0 animate-spin" />
          Reading up to {formatCount(pending.limit, 'record')} of {pending.schema_name} from
          NeoWiki…
        </p>
      )}
      {problem && <p className="text-destructive text-sm">{problem}</p>}
      <DialogFooter>
        <Button type="submit" disabled={!schema || !validLimit || busy}>
          Import
        </Button>
      </DialogFooter>
    </form>
  )
}
