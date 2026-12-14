import { screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { AnnotationAgreeArgs, AnnotationRunArgs } from '@/features/chat/annotationCards'
import { SetupPanel } from '@/features/chat/SetupPanel'
import { mockApi, renderWithProviders } from '@/test/utils'

afterEach(() => vi.unstubAllGlobals())

const state = {
  pages: 12,
  counts: { read: 5, 'not read': 7 },
  model: 'google/gemini-3.7-flash',
  setup: {
    version: 2,
    agreed: false,
    table: [
      { what: 'Model', choice: 'google/gemini-3.7-flash (on OpenRouter)' },
      { what: 'Names', choice: 'person, date' },
    ],
  },
}

describe('the cards for reading pages', () => {
  it('shows the setup to agree as a table, and that pages go to OpenRouter', async () => {
    const { calls } = mockApi([{ path: '/api/workspaces/w1/annotation', body: state }])
    renderWithProviders(
      <AnnotationAgreeArgs
        workspaceId="w1"
        argsText={JSON.stringify({ version: 2, purpose: 'Read the baptisms' })}
      />,
    )
    expect(await screen.findByText('person, date')).toBeInTheDocument()
    expect(screen.getByText('Read the baptisms')).toBeInTheDocument()
    expect(screen.getByTestId('annotation-agree-args')).toHaveTextContent(
      'The page images go to OpenRouter, with your OpenRouter key',
    )
    expect(calls[0]?.url).toBe('/api/workspaces/w1/annotation?version=2')
  })

  it('says how many pages a full run reads', async () => {
    mockApi([{ path: '/api/workspaces/w1/annotation', body: state }])
    renderWithProviders(
      <AnnotationRunArgs workspaceId="w1" argsText={JSON.stringify({ purpose: 'All of them' })} />,
    )
    expect(await screen.findByText(/Reads 7 pages of 12 with setup version 2/)).toBeInTheDocument()
  })

  it('shows the setup filling in above the chat while the questions are asked', async () => {
    const asking = {
      ...state,
      setup: {
        ...state.setup,
        questions: {
          questions: 3,
          answered: 1,
          next: 'figures',
          next_what: 'Figures and stamps',
          number: 2,
          rows: [
            { topic: 'leave_out', what: 'Pages to leave out', choice: 'none', state: 'usual' },
            {
              topic: 'tables',
              what: 'Tables',
              choice: 'as CSV',
              state: 'not needed',
              why: 'no tables on the pages',
            },
            { topic: 'names', what: 'Names', choice: 'person, date', state: 'chosen' },
            { topic: 'figures', what: 'Figures and stamps', choice: 'described', state: 'asking' },
          ],
        },
      },
    }
    mockApi([{ path: '/api/workspaces/w1/annotation', body: asking }])
    renderWithProviders(<SetupPanel workspaceId="w1" />)
    const panel = await screen.findByTestId('setup-panel')
    expect(panel).toHaveTextContent('version 2, question 2 of 3: Figures and stamps')
    expect(panel).toHaveTextContent('no tables on the pages')
    expect(screen.getByText('person, date').closest('tr')).toHaveTextContent('you chose')
    expect(screen.getByText('usual: described').closest('tr')).toHaveAttribute(
      'data-state',
      'asking',
    )
  })

  it('has no panel once the setup is agreed', async () => {
    const { calls } = mockApi([
      {
        path: '/api/workspaces/w1/annotation',
        body: { ...state, setup: { ...state.setup, agreed: true } },
      },
    ])
    renderWithProviders(<SetupPanel workspaceId="w1" />)
    await vi.waitFor(() => expect(calls.length).toBe(1))
    expect(screen.queryByTestId('setup-panel')).not.toBeInTheDocument()
  })
})
