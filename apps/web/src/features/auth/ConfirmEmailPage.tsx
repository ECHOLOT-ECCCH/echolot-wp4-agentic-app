import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { RequiredMark } from '@/features/auth/RequiredMark'
import { useConfirmEmail, useRegistrationInfo } from '@/lib/queries'

const MIN_PASSWORD = 12

/** The page behind the link in the confirmation e-mail (docs/PLAN.md 7.12). The person chooses
 *  their password here, so only someone who reads the mailbox can set it. It confirms on a click,
 *  not on load: mail systems open links to check them, and must not confirm for you. */
export function ConfirmEmailPage() {
  const token = new URLSearchParams(window.location.search).get('token') ?? ''
  const info = useRegistrationInfo()
  const confirm = useConfirmEmail()
  const [password, setPassword] = useState('')
  const [repeat, setRepeat] = useState('')
  const reviewer = info.data?.reviewer ?? 'An administrator'
  const mismatch = repeat !== '' && password !== repeat
  const complete = password.length >= MIN_PASSWORD && password === repeat

  function submit(event: React.FormEvent) {
    event.preventDefault()
    confirm.mutate({ token, password })
  }

  let content: React.ReactNode
  if (!token) {
    content = (
      <p className="text-sm">
        This link is incomplete. Open the link from the e-mail again, or copy all of it into the
        address bar.
      </p>
    )
  } else if (confirm.isSuccess) {
    content = (
      <output className="flex flex-col gap-3 text-sm">
        <p className="font-medium">Your address is confirmed</p>
        <p>
          {reviewer} will review your request. You will get an e-mail when it is approved; then sign
          in with your e-mail address and the password you chose.
        </p>
      </output>
    )
  } else {
    content = (
      <form onSubmit={submit} className="flex flex-col gap-4">
        <p className="text-sm">
          Choose your password, then confirm your e-mail address to send your request for review.
        </p>
        <div className="flex flex-col gap-2">
          <Label htmlFor="confirm-password">
            Password <RequiredMark />
          </Label>
          <Input
            id="confirm-password"
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            minLength={MIN_PASSWORD}
            required
            autoFocus
          />
          <p className="text-muted-foreground text-xs">At least {MIN_PASSWORD} characters.</p>
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="confirm-repeat">
            Password again <RequiredMark />
          </Label>
          <Input
            id="confirm-repeat"
            type="password"
            autoComplete="new-password"
            value={repeat}
            onChange={(event) => setRepeat(event.target.value)}
            aria-invalid={mismatch || undefined}
            required
          />
          {mismatch && <p className="text-destructive text-xs">The passwords differ.</p>}
        </div>
        {confirm.isError && (
          <p role="alert" className="text-destructive text-sm">
            {confirm.error.message}
          </p>
        )}
        <Button type="submit" disabled={!complete || confirm.isPending}>
          {confirm.isPending ? 'Confirming…' : 'Confirm my address'}
        </Button>
      </form>
    )
  }

  return (
    <div className="flex h-full items-center justify-center p-6">
      <div className="bg-card flex w-full max-w-sm flex-col gap-4 rounded-xl p-6 ring-1 ring-foreground/10">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">ECHOLOT Workbench</h1>
          <p className="text-muted-foreground text-sm">Request an account</p>
        </div>
        {content}
        <a href="/login" className="text-muted-foreground text-xs underline underline-offset-2">
          Go to sign in
        </a>
      </div>
    </div>
  )
}
