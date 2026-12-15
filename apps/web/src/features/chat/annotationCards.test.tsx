import { fireEvent, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { AnnotationAgreeArgs, AnnotationRunArgs } from '@/features/chat/annotationCards'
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
    fireEvent.click(await screen.findByText('Show the setup'))
    expect(screen.getByText('person, date')).toBeInTheDocument()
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
})
