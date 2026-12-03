import { fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { mockApi, renderWithProviders } from '@/test/utils'
import type { Workspace } from '@/lib/types'
import { usePreview } from '@/lib/uiActions'

vi.mock('@tanstack/react-router', async () => {
  const actual =
    await vi.importActual<typeof import('@tanstack/react-router')>('@tanstack/react-router')
  return {
    ...actual,
    Link: ({ children, ...rest }: { children: React.ReactNode; to?: string }) => (
      <a href={rest.to ?? '#'}>{children}</a>
    ),
  }
})

import { LeftPane } from '@/features/workspace/LeftPane'

afterEach(() => vi.unstubAllGlobals())

const workspace: Workspace = {
  id: 'w1',
  name: 'Basque people',
  description: 'ehkultura persons',
  created_at: '',
  updated_at: '',
}

const file = (over: Record<string, unknown>) => ({
  id: 'f1',
  workspace_id: 'w1',
  kind: 'input',
  name: 'people.csv',
  size: 2048,
  sha256: null,
  mime: 'text/csv',
  meta: { format: 'csv', record_count: 1234, columns: ['uri', 'name'] },
  created_at: '',
  ...over,
})

describe('LeftPane', () => {
  it('lists files with their record counts and opens them', async () => {
    mockApi([
      {
        path: '/api/workspaces/w1/files',
        body: [file({}), file({ id: 'f2', name: 'notes.txt', size: 10, meta: {} })],
      },
    ])
    renderWithProviders(<LeftPane workspace={workspace} />)
    expect(await screen.findByText('people.csv')).toBeInTheDocument()
    expect(screen.getByText('1,234 records')).toBeInTheDocument()
    expect(screen.getByText('10 B')).toBeInTheDocument()
    expect(screen.getByText(/Drop CSV, TSV, JSON or JSONL/)).toBeInTheDocument()
    fireEvent.click(screen.getByText('people.csv'))
    expect(usePreview.getState().target).toEqual({ kind: 'file', fileId: 'f1' })
    fireEvent.click(screen.getByText('Task notes'))
    expect(usePreview.getState().target).toEqual({ kind: 'task' })
  })

  it('opens the mapping, which says where a write-back puts values in NeoWiki', async () => {
    mockApi([
      { path: '/api/workspaces/w1/files', body: [] },
      {
        path: '/api/workspaces/w1/neowiki/mappings',
        body: [
          {
            id: 'm2',
            version: 2,
            schema_name: 'Person',
            rows: [],
            note: null,
            author: 'agent',
            created_at: '',
          },
        ],
      },
      {
        path: '/api/neowiki',
        body: { enabled: true, url: 'https://wiki.example.org', account: null },
      },
    ])
    renderWithProviders(<LeftPane workspace={workspace} />)
    fireEvent.click(await screen.findByRole('button', { name: /Mapping\s*v2/ }))
    expect(usePreview.getState().target).toEqual({ kind: 'mapping' })
  })

  it('says when there are no files yet', async () => {
    mockApi([{ path: '/api/workspaces/w1/files', body: [] }])
    renderWithProviders(<LeftPane workspace={workspace} />)
    expect(await screen.findByText('No files yet.')).toBeInTheDocument()
  })
})

describe('LeftPane: from NeoWiki', () => {
  const WIKI = 'https://wiki.example.org'
  const account = { username: 'Ana@bot', updated_at: '', last_used_at: null }
  const imported = file({
    id: 'f9',
    name: 'neowiki-person-2026-12-03-1000.jsonl',
    mime: 'application/x-ndjson',
    meta: {
      format: 'jsonl',
      record_count: 20,
      columns: ['_neowiki', 'label'],
      neowiki: { wiki: WIKI, schema: 'Person', account: 'Ana@bot', count: 20, complete: false },
    },
  })

  it('is not offered when the server has no NeoWiki', async () => {
    mockApi([
      { path: '/api/neowiki', body: { enabled: false, url: null, account: null } },
      { path: '/api/workspaces/w1/files', body: [] },
    ])
    renderWithProviders(<LeftPane workspace={workspace} />)
    expect(await screen.findByText('No files yet.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'From NeoWiki' })).not.toBeInTheDocument()
  })

  it('sends a user without a bot password to Settings → Keys', async () => {
    mockApi([
      { path: '/api/neowiki', body: { enabled: true, url: WIKI, account: null } },
      { path: '/api/workspaces/w1/files', body: [] },
    ])
    renderWithProviders(<LeftPane workspace={workspace} />)
    fireEvent.click(await screen.findByRole('button', { name: 'From NeoWiki' }))
    expect(await screen.findByText(/Add your NeoWiki bot password in/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Settings → Keys' })).toHaveAttribute(
      'href',
      '/settings',
    )
    expect(screen.queryByLabelText('Schema')).not.toBeInTheDocument()
  })

  it("imports a Schema's records, then refreshes the files and opens the new one", async () => {
    const { calls, fetchMock } = mockApi([
      { path: '/api/neowiki/schemas', body: ['Name', 'Person', 'Statement'] },
      { path: '/api/neowiki', body: { enabled: true, url: WIKI, account } },
      { method: 'POST', path: '/api/workspaces/w1/files/neowiki', status: 201, body: imported },
      { path: '/api/workspaces/w1/files', body: [imported] },
    ])
    // the import waits until the test has seen its progress
    const answer = fetchMock.getMockImplementation()!
    let release = () => {}
    const held = new Promise<void>((resolve) => (release = resolve))
    fetchMock.mockImplementation(async (input, init) => {
      if (init?.method === 'POST') await held
      return answer(input, init)
    })
    const fileLists = () =>
      calls.filter((c) => c.method === 'GET' && c.url === '/api/workspaces/w1/files').length

    renderWithProviders(<LeftPane workspace={workspace} />)
    fireEvent.click(await screen.findByRole('button', { name: 'From NeoWiki' }))
    expect(await screen.findByRole('option', { name: 'Person' })).toBeInTheDocument()
    const importButton = screen.getByRole('button', { name: 'Import' })
    expect(importButton).toBeDisabled() // no Schema chosen yet
    fireEvent.change(screen.getByLabelText('Schema'), { target: { value: 'Person' } })
    const howMany = screen.getByLabelText('How many')
    expect(howMany).toHaveValue(1000)
    fireEvent.change(howMany, { target: { value: '20' } })
    fireEvent.click(importButton)

    expect(
      await screen.findByText(/Reading up to 20 records of Person from NeoWiki/),
    ).toBeInTheDocument()
    const before = fileLists()
    release()
    await waitFor(() =>
      expect(usePreview.getState().target).toEqual({ kind: 'file', fileId: 'f9' }),
    )
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      schema_name: 'Person',
      limit: 20,
    })
    expect(fileLists()).toBeGreaterThan(before)
    expect(screen.queryByText(/Reading up to/)).not.toBeInTheDocument()
  })

  it('can keep only the names of the records each record links to', async () => {
    const { calls } = mockApi([
      { path: '/api/neowiki/schemas', body: ['Person'] },
      { path: '/api/neowiki', body: { enabled: true, url: WIKI, account } },
      { method: 'POST', path: '/api/workspaces/w1/files/neowiki', status: 201, body: imported },
      { path: '/api/workspaces/w1/files', body: [imported] },
    ])
    renderWithProviders(<LeftPane workspace={workspace} />)
    fireEvent.click(await screen.findByRole('button', { name: 'From NeoWiki' }))
    await screen.findByRole('option', { name: 'Person' })
    fireEvent.change(screen.getByLabelText('Schema'), { target: { value: 'Person' } })
    const linked = screen.getByLabelText('Linked records')
    expect(linked).toHaveValue('read')
    fireEvent.change(linked, { target: { value: 'names' } })
    fireEvent.click(screen.getByRole('button', { name: 'Import' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      schema_name: 'Person',
      limit: 1000,
      follow: [],
    })
  })

  it('shows why an import failed', async () => {
    mockApi([
      { path: '/api/neowiki/schemas', body: ['Person'] },
      { path: '/api/neowiki', body: { enabled: true, url: WIKI, account } },
      {
        method: 'POST',
        path: '/api/workspaces/w1/files/neowiki',
        status: 502,
        body: { detail: 'NeoWiki did not answer' },
      },
      { path: '/api/workspaces/w1/files', body: [] },
    ])
    renderWithProviders(<LeftPane workspace={workspace} />)
    fireEvent.click(await screen.findByRole('button', { name: 'From NeoWiki' }))
    await screen.findByRole('option', { name: 'Person' })
    fireEvent.change(screen.getByLabelText('Schema'), { target: { value: 'Person' } })
    fireEvent.click(screen.getByRole('button', { name: 'Import' }))
    expect(await screen.findByText('NeoWiki did not answer')).toBeInTheDocument()
  })
})
