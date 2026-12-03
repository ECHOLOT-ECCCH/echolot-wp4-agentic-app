import { ExternalLinkIcon, KeyRoundIcon } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { formatDate } from '@/lib/format'
import { botPasswordsUrl } from '@/lib/neowiki'
import {
  useDeleteNeoWikiAccount,
  useNeoWiki,
  useSaveNeoWikiAccount,
  useTestNeoWikiAccount,
} from '@/lib/queries'
import type { NeoWikiAccount } from '@/lib/types'

/** The user's NeoWiki bot password (docs/PLAN.md M7.2): records come from NeoWiki and go back
 *  to it under the user's own account. The browser sees only the user name. */
export function NeoWikiSection() {
  const status = useNeoWiki()
  return (
    <section className="flex flex-col gap-2">
      <h2 className="font-medium">NeoWiki</h2>
      {status.isPending && <p className="text-muted-foreground text-sm">Loading…</p>}
      {status.isError && <p className="text-destructive text-sm">{status.error.message}</p>}
      {status.data && !status.data.enabled && (
        <p className="text-muted-foreground text-sm">NeoWiki is not set up on this server.</p>
      )}
      {status.data?.enabled && status.data.url && (
        <NeoWikiAccountCard url={status.data.url} account={status.data.account} />
      )}
    </section>
  )
}

function NeoWikiAccountCard({ url, account }: { url: string; account: NeoWikiAccount | null }) {
  const [editing, setEditing] = useState(false)
  const [username, setUsername] = useState(account?.username ?? '')
  const [password, setPassword] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const save = useSaveNeoWikiAccount()
  const test = useTestNeoWikiAccount()
  const remove = useDeleteNeoWikiAccount()
  const showForm = !account || editing
  const onError = (error: Error) => setProblem(error.message)

  function submit(event: React.FormEvent) {
    event.preventDefault()
    setProblem(null)
    save.mutate(
      { username: username.trim(), password },
      {
        onSuccess: (saved) => {
          setPassword('')
          setEditing(false)
          toast.success(`NeoWiki: signed in as ${saved.username}`)
        },
        onError,
      },
    )
  }

  function runTest() {
    setProblem(null)
    test.mutate(undefined, {
      onSuccess: (tested) => toast.success(`NeoWiki: signed in as ${tested.username}`),
      onError,
    })
  }

  function runRemove() {
    setProblem(null)
    remove.mutate(undefined, {
      onSuccess: () => {
        setEditing(false)
        setUsername('')
        toast.success('NeoWiki: bot password removed')
      },
      onError,
    })
  }

  return (
    <>
      <p className="text-muted-foreground text-sm">
        The app reads records from{' '}
        <a href={url} target="_blank" rel="noreferrer" className="underline">
          {url}
        </a>{' '}
        and writes them back under your own account, with a bot password. It is stored encrypted on
        this server and used only by the app; the agent and the runner never see it.
      </p>
      <p className="text-muted-foreground text-sm">
        Make a bot password at the wiki's{' '}
        <a
          href={botPasswordsUrl(url)}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 underline"
        >
          Special:BotPasswords <ExternalLinkIcon className="size-3" />
        </a>{' '}
        with the grants “Edit existing pages” and “Create, edit, and move pages”, and “High-volume
        (bot) access” for large write-backs.
      </p>
      <div className="flex flex-col gap-3 rounded-lg border p-3">
        <div className="flex flex-wrap items-center gap-2">
          <KeyRoundIcon className="text-muted-foreground size-4" />
          <div className="min-w-0 flex-1">
            <div className="font-medium">
              {account ? `Signed in as ${account.username}` : 'No bot password yet'}
            </div>
            {account && (
              <div className="text-muted-foreground text-xs">
                {account.last_used_at
                  ? `Last used ${formatDate(account.last_used_at)}`
                  : 'Not used yet'}
              </div>
            )}
          </div>
          {account && (
            <>
              <Button size="sm" variant="outline" disabled={test.isPending} onClick={runTest}>
                {test.isPending ? 'Testing…' : 'Test'}
              </Button>
              <Button
                size="sm"
                variant="outline"
                onClick={() => {
                  setEditing((v) => !v)
                  setProblem(null)
                }}
              >
                {editing ? 'Cancel' : 'Replace'}
              </Button>
              <Button
                size="sm"
                variant="destructive"
                disabled={remove.isPending}
                onClick={runRemove}
              >
                Remove
              </Button>
            </>
          )}
        </div>
        {showForm && (
          <form onSubmit={submit} className="flex flex-col gap-2 sm:flex-row sm:items-end">
            <div className="flex flex-1 flex-col gap-1">
              <Label htmlFor="neowiki-username">User name</Label>
              <Input
                id="neowiki-username"
                autoComplete="off"
                placeholder="Name@bot"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
              />
            </div>
            <div className="flex flex-1 flex-col gap-1">
              <Label htmlFor="neowiki-password">Password</Label>
              <Input
                id="neowiki-password"
                type="password"
                autoComplete="off"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>
            <Button type="submit" disabled={!username.trim() || !password || save.isPending}>
              {save.isPending ? 'Signing in…' : 'Save'}
            </Button>
          </form>
        )}
        {showForm && (
          <p className="text-muted-foreground text-xs">
            A bot password's user name looks like Name@bot. Saving signs in to NeoWiki first.
          </p>
        )}
        {problem && <p className="text-destructive text-sm">{problem}</p>}
      </div>
    </>
  )
}
