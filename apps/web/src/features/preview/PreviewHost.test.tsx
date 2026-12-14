import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { PreviewHost } from '@/features/preview/PreviewHost'
import { usePreview } from '@/lib/uiActions'
import { mockApi, renderWithProviders } from '@/test/utils'

const file = {
  id: 'f1',
  workspace_id: 'w1',
  kind: 'input',
  name: 'people.csv',
  size: 4096,
  sha256: null,
  mime: 'text/csv',
  meta: { format: 'csv', record_count: 120, columns: ['uri', 'name'] },
  created_at: '',
}

function page(offset: number) {
  const rows = Array.from({ length: Math.min(50, 120 - offset) }, (_, i) => offset + i)
  return {
    total: 120,
    offset,
    columns: ['uri', 'name'],
    records: rows.map((row) => ({ row, record: { uri: `u${row}`, name: `Name ${row}` } })),
  }
}

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn()
  mockApi([
    { path: '/api/workspaces/w1/files/f1/records?offset=0', body: page(0) },
    { path: '/api/workspaces/w1/files/f1/records?offset=50', body: page(50) },
    { path: '/api/workspaces/w1/files/f1/records?offset=100', body: page(100) },
    { path: '/api/workspaces/w1/files', body: [file] },
  ])
})
afterEach(() => {
  vi.unstubAllGlobals()
  usePreview.getState().clear()
})

describe('PreviewHost records view', () => {
  it('pages through records and selects a row', async () => {
    act(() => usePreview.getState().openFile('f1'))
    renderWithProviders(<PreviewHost workspaceId="w1" />)
    expect(await screen.findByText('Name 0')).toBeInTheDocument()
    expect(screen.getByText('rows 0–49 of 120')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Next page' }))
    expect(await screen.findByText('Name 50')).toBeInTheDocument()
    fireEvent.click(screen.getByText('Name 57'))
    expect(usePreview.getState().target).toEqual({ kind: 'file', fileId: 'f1', row: 57 })
    expect(screen.getByText('Name 57').closest('tr')).toHaveAttribute('aria-selected', 'true')
  })

  it('jumps to the page of a row the agent opened', async () => {
    act(() => usePreview.getState().apply({ type: 'open_file', file_id: 'f1', row: 103 }))
    renderWithProviders(<PreviewHost workspaceId="w1" />)
    expect(await screen.findByText('Name 103')).toBeInTheDocument()
    expect(screen.getByText('rows 100–119 of 120')).toBeInTheDocument()
  })
})

describe('PreviewHost: a file from NeoWiki', () => {
  const imported = (neowiki: Record<string, unknown>) => ({
    ...file,
    id: 'f2',
    name: 'neowiki-person-2026-12-03-1000.jsonl',
    mime: 'application/x-ndjson',
    meta: { format: 'jsonl', record_count: 120, columns: ['uri', 'name'], neowiki },
  })
  const origin = {
    wiki: 'https://wiki.example.org',
    schema: 'Person',
    account: 'Ana@bot',
    imported_at: '2026-12-03T10:00:00+00:00',
    count: 120,
    complete: true,
    check: { records_wanting: 0, violations: [] },
  }

  function show(neowiki: Record<string, unknown>) {
    mockApi([
      { path: '/api/workspaces/w1/files/f2/records?offset=0', body: page(0) },
      { path: '/api/workspaces/w1/files', body: [file, imported(neowiki)] },
    ])
    act(() => usePreview.getState().openFile('f2'))
    renderWithProviders(<PreviewHost workspaceId="w1" />)
  }

  it('says where the records came from', async () => {
    show(origin)
    const banner = await screen.findByTestId('neowiki-banner')
    expect(banner).toHaveTextContent(
      /^From NeoWiki: Schema Person, 120 records, imported .+ as Ana@bot\.$/,
    )
    expect(await screen.findByText('Name 0')).toBeInTheDocument()
  })

  it('says when the Schema has more, and what the records lack', async () => {
    show({
      ...origin,
      complete: false,
      check: {
        records_wanting: 20,
        violations: [
          { property: 'Equivalent', code: 'required', severity: 'warning', records: 20 },
          { property: 'Name', code: 'required', severity: 'warning', records: 1 },
        ],
      },
    })
    const banner = await screen.findByTestId('neowiki-banner')
    expect(banner).toHaveTextContent('These are the first 120; the Schema has more.')
    expect(banner).toHaveTextContent(
      '20 records lack something: Equivalent required (warning) in 20 records; ' +
        'Name required (warning) in 1 record.',
    )
  })

  it('says what it read of the records they link to', async () => {
    show({ ...origin, follow: ['*'], linked: { read: 12, unreadable: 1, unused_paths: [] } })
    const banner = await screen.findByTestId('neowiki-banner')
    expect(banner).toHaveTextContent(
      'Linked records read in full, one step away: 12 records. ' +
        '1 linked record could not be read and shows its ID.',
    )
  })

  it('says when it kept the names of linked records only, or what matched no link', async () => {
    show({
      ...origin,
      follow: ['Gender', 'Nickname'],
      linked: { read: 2, unreadable: 0, unused_paths: ['Nickname'] },
    })
    const chosen = await screen.findByTestId('neowiki-banner')
    expect(chosen).toHaveTextContent(
      'Linked records read in full: Gender, Nickname (2 records). No record links through Nickname.',
    )
  })

  it('shows no banner for other files', async () => {
    act(() => usePreview.getState().openFile('f1'))
    renderWithProviders(<PreviewHost workspaceId="w1" />)
    expect(await screen.findByText('Name 0')).toBeInTheDocument()
    expect(screen.queryByTestId('neowiki-banner')).not.toBeInTheDocument()
  })
})

describe('PreviewHost: records that hold records', () => {
  const baroja = {
    Label: 'Pío Baroja',
    Equivalent: 'http://www.wikidata.org/entity/Q220980',
    Name: [{ Name: 'Pío Baroja y Nessi', _neowiki: { subject: 'sName', schema: 'Name' } }],
    Identifier: [
      { Type: 'VIAF', Value: '71394592', _neowiki: { subject: 'sId1' } },
      { Type: 'GND', Value: '118652508', _neowiki: { subject: 'sId2' } },
    ],
    Gender: [
      {
        Label: 'male',
        URL: 'http://www.wikidata.org/entity/Q6581097',
        _neowiki: { subject: 'sMale', schema: 'Gender Types', link: true },
      },
    ],
    'NeoWiki record': 'https://wiki.example.org/wiki/Special:Subject/sBaroja',
    _neowiki: { subject: 'sBaroja', schema: 'Person' },
  }
  const trees = {
    ...file,
    id: 'f3',
    name: 'neowiki-person.jsonl',
    mime: 'application/x-ndjson',
    meta: {
      format: 'jsonl',
      record_count: 1,
      columns: ['Label', 'Name', 'Equivalent', 'Identifier', 'Gender', 'NeoWiki record'],
      nested: true,
      paths: [
        'Label',
        'Name',
        'Equivalent',
        'Identifier · Type',
        'Identifier · Value',
        'Gender',
        'Gender · URL',
        'NeoWiki record',
      ],
      list_columns: ['Equivalent', 'Gender'],
      neowiki: {
        wiki: 'https://wiki.example.org',
        schema: 'Person',
        account: 'Ana@bot',
        imported_at: '2026-12-03T10:00:00+00:00',
        count: 1,
        complete: true,
        records: 'tree',
        subject_url: 'https://wiki.example.org/wiki/Special:Subject/{id}',
      },
    },
  }

  function show(row?: number) {
    const { calls } = mockApi([
      {
        path: '/api/workspaces/w1/files/f3/records?offset=0',
        body: { total: 1, offset: 0, columns: [], records: [{ row: 0, record: baroja }] },
      },
      {
        method: 'PUT',
        path: '/api/workspaces/w1/files/f3/list-columns',
        body: { ...trees, meta: { ...trees.meta, list_columns: ['Equivalent'] } },
      },
      { path: '/api/workspaces/w1/files', body: [file, trees] },
    ])
    act(() => usePreview.getState().openFile('f3', row))
    renderWithProviders(<PreviewHost workspaceId="w1" />)
    return calls
  }

  it('lists the records by their label and the chosen fields', async () => {
    show()
    expect(await screen.findByRole('columnheader', { name: 'Gender' })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Equivalent' })).toBeInTheDocument()
    expect(await screen.findByRole('cell', { name: 'male' })).toBeInTheDocument()
    expect(screen.getByText('Pick a record above to see it whole.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('cell', { name: 'Pío Baroja' }))
    expect(usePreview.getState().target).toEqual({ kind: 'file', fileId: 'f3', row: 0 })
  })

  it('stores the fields the list shows, in the order of the paths', async () => {
    const calls = show()
    fireEvent.click(await screen.findByRole('button', { name: 'Fields' }))
    fireEvent.click(await screen.findByRole('menuitemcheckbox', { name: 'Name' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true))
    const put = calls.find((c) => c.method === 'PUT')
    expect(put?.body).toEqual({ columns: ['Name', 'Equivalent', 'Gender'] })
  })

  it('shows the selected record as a tree: parts with their fields, links by name', async () => {
    show(0)
    const tree = await screen.findByTestId('record-tree')
    expect(tree).toHaveTextContent('Pío Baroja y Nessi')
    expect(screen.getAllByTestId('record-part')).toHaveLength(2)
    expect(tree).toHaveTextContent('VIAF')
    expect(tree).not.toHaveTextContent('sBaroja')
    expect(screen.getByRole('link', { name: 'NeoWiki record' })).toHaveAttribute(
      'href',
      'https://wiki.example.org/wiki/Special:Subject/sBaroja',
    )
    expect(screen.getByRole('link', { name: 'male in NeoWiki' })).toHaveAttribute(
      'href',
      'https://wiki.example.org/wiki/Special:Subject/sMale',
    )
    // a linked record read in full opens in place
    expect(tree).not.toHaveTextContent('Q6581097')
    fireEvent.click(screen.getByRole('button', { name: 'male' }))
    expect(tree).toHaveTextContent('Q6581097')
  })
})
