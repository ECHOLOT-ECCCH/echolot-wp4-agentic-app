import { act, fireEvent, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { PageViewer } from '@/features/preview/PageViewer'
import { PreviewHost } from '@/features/preview/PreviewHost'
import { targetFor, usePreview } from '@/lib/uiActions'
import type { FileRecord, PagesMeta } from '@/lib/types'
import { mockApi, renderWithProviders } from '@/test/utils'

const scan = {
  id: 'p1',
  workspace_id: 'w1',
  kind: 'input',
  name: 'register.pdf',
  size: 2048,
  sha256: null,
  mime: 'application/pdf',
  meta: {
    pages: {
      kind: 'pdf',
      count: 3,
      sizes: [
        [1700, 2200],
        [2200, 1700],
        [1700, 2200],
      ],
    },
  },
  created_at: '',
} as FileRecord & { meta: { pages: PagesMeta } }

afterEach(() => {
  vi.unstubAllGlobals()
  usePreview.getState().clear()
})

const pageSrc = () => screen.getByRole('img').getAttribute('src') ?? ''

describe('the page viewer', () => {
  it('shows a scan one page at a time, as a PNG from the server', () => {
    renderWithProviders(<PageViewer workspaceId="w1" file={scan} />)
    expect(screen.getByText('Page 1 of 3')).toBeInTheDocument()
    expect(pageSrc()).toMatch(/^\/api\/workspaces\/w1\/files\/p1\/pages\/1\?width=\d+00$/)
    expect(screen.getByRole('button', { name: 'Previous page' })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'Next page' }))
    expect(screen.getByText('Page 2 of 3')).toBeInTheDocument()
    expect(screen.getByText('2200 × 1700 px')).toBeInTheDocument()
    expect(pageSrc()).toContain('/pages/2?')
  })

  it('draws regions over the page in the page’s own pixels', () => {
    renderWithProviders(
      <PageViewer
        workspaceId="w1"
        file={scan}
        regions={[{ x: 100, y: 200, w: 300, h: 50, label: 'Francisco Goya', kind: 'person' }]}
      />,
    )
    const svg = screen.getByTestId('page-regions')
    expect(svg).toHaveAttribute('viewBox', '0 0 1700 2200')
    expect(svg.querySelector('rect')).toHaveAttribute('x', '100')
    expect(svg).toHaveTextContent('Francisco Goya')
  })

  it('opens the page the agent names, and the host shows the page count', async () => {
    expect(targetFor({ type: 'open_file', file_id: 'p1', page: 3 })).toEqual({
      kind: 'file',
      fileId: 'p1',
      page: 3,
    })
    mockApi([{ path: '/api/workspaces/w1/files', body: [scan] }])
    act(() => usePreview.getState().apply({ type: 'open_file', file_id: 'p1', page: 3 }))
    renderWithProviders(<PreviewHost workspaceId="w1" />)
    expect(await screen.findByText('Page 3 of 3')).toBeInTheDocument()
    expect(screen.getByText(/3 pages/)).toBeInTheDocument()
  })

  it('draws what was read on the page and shows its text', async () => {
    mockApi([
      {
        path: '/api/workspaces/w1/files/p1/pages/1/annotations',
        body: {
          status: 'read',
          model: 'google/gemini-3.7-flash',
          current: true,
          regions: [
            {
              kind: 'text',
              writing: 'handwritten',
              box: { x: 10, y: 20, w: 300, h: 40 },
              text: 'Juan de Goya',
            },
            {
              kind: 'table',
              writing: 'typed',
              rows: [
                ['Name', 'Year'],
                ['Goya', '1746'],
              ],
            },
          ],
          names: [{ kind: 'person', text: 'Juan de Goya', normal: 'Juan de Goya', region: 0 }],
        },
      },
    ])
    renderWithProviders(<PageViewer workspaceId="w1" file={scan} />)
    expect(await screen.findByText('Read: 2 regions, 1 names')).toBeInTheDocument()
    const rect = screen.getByTestId('page-regions').querySelector('rect')
    expect(rect).toHaveAttribute('width', '300')
    expect(rect).toHaveAttribute('stroke', '#9333ea') // handwritten
    fireEvent.click(screen.getByRole('button', { name: 'Show the text read' }))
    const text = screen.getByTestId('page-text')
    expect(text).toHaveTextContent('Juan de Goya')
    expect(text).toHaveTextContent('1746')
    fireEvent.click(screen.getByRole('button', { name: 'Show the regions' }))
    expect(screen.queryByTestId('page-regions')).not.toBeInTheDocument()
  })
})
