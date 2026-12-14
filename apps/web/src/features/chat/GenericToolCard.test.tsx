import type { ToolCallMessagePartProps } from '@assistant-ui/react'
import { fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { isAwaitingDecision, makeGenericToolCard } from '@/features/chat/GenericToolCard'
import { TOOL_LABELS } from '@/features/chat/toolLabels'
import { mockApi, renderWithProviders } from '@/test/utils'

afterEach(() => vi.unstubAllGlobals())

const WIKI = 'https://wiki.example.org'
const RUN = '6f1c9a52-0d7e-4b8a-9a43-2f9a7c1e5b10'
const PREVIEW = `/api/workspaces/w1/runs/${RUN}/neowiki/preview`
const STATUS = { path: '/api/neowiki', body: { enabled: true, url: WIKI, account: null } }
const ARGS = { run_id: RUN, purpose: 'Add the Wikidata links you chose', mapping_version: 1 }

const Card = makeGenericToolCard('w1')

/** The props assistant-ui gives a neowiki_write_back call; only what the card reads. */
function part(over: Partial<ToolCallMessagePartProps>): ToolCallMessagePartProps {
  return {
    type: 'tool-call',
    toolCallId: 'call-1',
    toolName: 'neowiki_write_back',
    args: ARGS,
    argsText: JSON.stringify(ARGS),
    addResult: vi.fn(),
    resume: vi.fn(),
    ...over,
  } as unknown as ToolCallMessagePartProps
}

const waiting = (respondToApproval = vi.fn()) =>
  part({
    status: { type: 'requires-action', reason: 'interrupt' },
    approval: { id: 'approval-1' },
    respondToApproval,
  })

describe('the neowiki_write_back approval card', () => {
  it('shows the preview with Allow and Deny before the decision', async () => {
    mockApi([
      {
        method: 'POST',
        path: PREVIEW,
        body: {
          wiki: WIKI,
          schema_name: 'Person',
          mapping_version: 1,
          rows: [{ field: 'Equivalent', value: '{qid}', if_set: 'keep', if_empty: 'skip' }],
          records: 2,
          changes: 2,
          counts: { write: 1, same: 1 },
          rules: [{ field: 'Equivalent', counts: { write: 1, same: 1 } }],
          examples: [],
        },
      },
      STATUS,
    ])
    const respond = vi.fn()
    renderWithProviders(<Card {...waiting(respond)} />)
    expect(screen.getByText('Writing to NeoWiki')).toBeInTheDocument()
    expect(screen.getByText('Add the Wikidata links you chose')).toBeInTheDocument()
    expect(await screen.findByTestId('neowiki-write-back-preview')).toHaveTextContent(
      '2 records, 2 changes: 1 to write · 1 already so',
    )
    fireEvent.click(screen.getByRole('button', { name: 'Allow' }))
    await waitFor(() => expect(respond).toHaveBeenCalledWith({ approved: true }))
  })

  it('keeps Allow and Deny usable when the preview is refused', async () => {
    mockApi([
      {
        method: 'POST',
        path: PREVIEW,
        status: 502,
        body: { detail: 'NeoWiki did not answer' },
      },
      STATUS,
    ])
    const respond = vi.fn()
    renderWithProviders(<Card {...waiting(respond)} />)
    expect(await screen.findByText('No preview: NeoWiki did not answer')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Allow' })).toBeEnabled()
    fireEvent.click(screen.getByRole('button', { name: 'Deny' }))
    await waitFor(() => expect(respond).toHaveBeenCalledWith({ approved: false }))
  })

  it('once decided, shows the call and its result like the other cards, without a preview', async () => {
    const { calls } = mockApi([STATUS])
    renderWithProviders(
      <Card
        {...part({
          status: { type: 'complete' },
          approval: { id: 'approval-1', approved: true },
          result: {
            summary: 'The write-back ended: 1 written, 1 already so',
            data: { status: 'done', counts: { written: 1, same: 1 } },
          },
        })}
      />,
    )
    // a decided card opens like the others: folded, its label and the result inside
    fireEvent.click(screen.getByText('Writing to NeoWiki'))
    expect(await screen.findByText('The write-back ended: 1 written, 1 already so')).toBeVisible()
    expect(screen.getByText('Add the Wikidata links you chose')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Allow' })).not.toBeInTheDocument()
    expect(screen.queryByTestId('neowiki-write-back-preview')).not.toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })
})

describe('approval-gated calls', () => {
  it('wait for the user until the approval has an answer', () => {
    const pending = { type: 'requires-action', reason: 'interrupt' } as const
    expect(isAwaitingDecision(pending, { id: 'a' })).toBe(true)
    expect(isAwaitingDecision(pending, undefined)).toBe(true)
    expect(isAwaitingDecision(pending, { id: 'a', approved: true })).toBe(false)
    expect(isAwaitingDecision(pending, { id: 'a', approved: false })).toBe(false)
    expect(isAwaitingDecision(pending, { id: 'a', resolution: 'expired' })).toBe(false)
    expect(isAwaitingDecision({ type: 'running' }, { id: 'a' })).toBe(false)
    expect(isAwaitingDecision({ type: 'complete' }, { id: 'a', approved: true })).toBe(false)
  })

  it('label the NeoWiki tools', () => {
    expect(
      [
        'neowiki_schemas',
        'neowiki_import',
        'neowiki_preview_write_back',
        'neowiki_write_back',
        'neowiki_write_back_status',
      ].map((name) => TOOL_LABELS[name]),
    ).toEqual([
      'Reading the NeoWiki Schemas',
      'Importing from NeoWiki',
      'Previewing a write-back to NeoWiki',
      'Writing to NeoWiki',
      'Checking a write-back',
    ])
  })
})
