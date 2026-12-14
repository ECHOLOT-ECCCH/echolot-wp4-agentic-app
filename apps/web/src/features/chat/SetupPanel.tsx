import { ChevronDownIcon, ChevronRightIcon } from 'lucide-react'
import { useState } from 'react'

import { SetupTable } from '@/features/chat/annotationCards'
import { useAnnotationState } from '@/lib/queries'

/** The setup for reading pages as it fills in (docs/PLAN.md M10.4): above the chat while the
 *  agent asks its questions, until the user agrees it on a card. */
export function SetupPanel({ workspaceId }: { workspaceId: string }) {
  const state = useAnnotationState(workspaceId, null)
  const [open, setOpen] = useState(true)
  const setup = state.data?.setup
  const questions = setup?.questions
  if (!setup || setup.agreed || !questions || questions.questions === 0) return null
  const where = questions.next_what
    ? `question ${questions.number} of ${questions.questions}: ${questions.next_what}`
    : 'every question answered; agree it on the card in the chat'
  return (
    <div className="bg-muted/40 shrink-0 border-b text-sm" data-testid="setup-panel">
      <button
        type="button"
        className="flex w-full items-center gap-1 px-3 py-1.5 text-left"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        {open ? (
          <ChevronDownIcon className="size-3.5" />
        ) : (
          <ChevronRightIcon className="size-3.5" />
        )}
        <span className="font-medium">Setting up the reading</span>
        <span className="text-muted-foreground truncate">
          · version {setup.version}, {where}
        </span>
      </button>
      {open && (
        <div className="max-h-64 overflow-auto px-3 pb-2">
          <SetupTable rows={questions.rows} />
        </div>
      )}
    </div>
  )
}
