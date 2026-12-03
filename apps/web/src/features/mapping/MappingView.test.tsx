import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { MappingView } from '@/features/mapping/MappingView'
import { usePreview } from '@/lib/uiActions'
import { mockApi, renderWithProviders } from '@/test/utils'

afterEach(() => {
  vi.unstubAllGlobals()
  usePreview.getState().clear()
})

const ENTITY = 'http://www.wikidata.org/entity/{qid}'
const BASE = '/api/workspaces/w1/neowiki/mappings'
const mapping = (version: number, rows: unknown[]) => ({
  id: `m${version}`,
  version,
  schema_name: 'Person',
  rows,
  note: version === 2 ? 'names too' : null,
  author: version === 2 ? 'user' : 'agent',
  created_at: '2026-12-03T10:40:00Z',
})
const equivalent = { field: 'Equivalent', value: ENTITY, if_set: 'keep', if_empty: 'skip' }
const name = { field: 'Name', value: '{name}', if_set: 'replace', if_empty: 'remove' }
const shape = {
  schema_name: 'Person',
  description: null,
  dependent: false,
  properties: [
    {
      name: 'Name',
      type: 'relation',
      part_of_the_record: ['Name'],
      fields: [{ name: 'Name', type: 'text' }],
    },
    { name: 'Equivalent', type: 'url' },
    { name: 'Gender', type: 'relation', links_to: ['Gender Types'] },
  ],
  links: { Gender: ['Gender Types'] },
  linked_records: {},
}
const file = {
  id: 'f1',
  workspace_id: 'w1',
  kind: 'input',
  name: 'neowiki-person.jsonl',
  size: 1,
  sha256: null,
  mime: 'application/x-ndjson',
  meta: { format: 'jsonl', record_count: 2, neowiki: { schema: 'Person' } },
  created_at: '',
}

describe('the mapping', () => {
  it('shows a version as a table, and the others to choose from', async () => {
    mockApi([{ path: BASE, body: [mapping(2, [equivalent, name]), mapping(1, [equivalent])] }])
    renderWithProviders(<MappingView workspaceId="w1" />)
    const view = await screen.findByTestId('mapping-view')
    const rows = within(view).getAllByRole('row')
    expect(rows.map((r) => r.textContent)).toEqual([
      'In NeoWikiValueIf it holds a valueIf the value is empty',
      `Equivalent${ENTITY}keep what NeoWiki hasleave the field alone`,
      'Name{name}replace itremove what it holds',
    ])
    expect(view).toHaveTextContent('Schema Person')
    expect(view).toHaveTextContent('names too')
    fireEvent.change(within(view).getByLabelText('Mapping version'), { target: { value: '1' } })
    expect(usePreview.getState().target).toEqual({ kind: 'mapping', version: 1 })
  })

  it('edits a version into a new one, with the Schema’s fields to choose from', async () => {
    const { calls } = mockApi([
      { path: '/api/neowiki/schemas/Person', body: shape },
      { method: 'POST', path: BASE, status: 201, body: mapping(3, [equivalent, name]) },
      { path: BASE, body: [mapping(1, [equivalent])] },
    ])
    renderWithProviders(<MappingView workspaceId="w1" />)
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }))
    const editor = await screen.findByTestId('mapping-editor')
    fireEvent.click(within(editor).getByRole('button', { name: 'Add a row' }))
    const field = await within(editor).findByLabelText('Row 2: field')
    // the record's own values, its parts' fields and its links
    await waitFor(() =>
      expect(
        within(field)
          .getAllByRole('option')
          .map((o) => o.textContent),
      ).toEqual([
        'a field…',
        'Name (text)',
        'Name (a whole part)',
        'Equivalent (url)',
        'Gender (link to Gender Types)',
      ]),
    )
    fireEvent.change(field, { target: { value: 'Name' } })
    fireEvent.change(within(editor).getByLabelText('Row 2: value'), { target: { value: '{name}' } })
    fireEvent.change(within(editor).getByLabelText('Row 2: if it holds a value'), {
      target: { value: 'replace' },
    })
    fireEvent.change(within(editor).getByLabelText('Row 2: if the value is empty'), {
      target: { value: 'remove' },
    })
    fireEvent.change(within(editor).getByLabelText('Version note'), {
      target: { value: 'names too' },
    })
    fireEvent.click(within(editor).getByRole('button', { name: 'Save as new version' }))
    await waitFor(() =>
      expect(usePreview.getState().target).toEqual({ kind: 'mapping', version: 3 }),
    )
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      schema_name: 'Person',
      rows: [equivalent, name],
      note: 'names too',
    })
  })

  it('says how a link finds its record, and what a missing one is created with', async () => {
    const { calls } = mockApi([
      {
        path: '/api/neowiki/schemas/Person',
        body: { ...shape, linked_records: { 'Gender Types': ['URL (url)'] } },
      },
      { method: 'POST', path: BASE, status: 201, body: mapping(2, [equivalent]) },
      { path: BASE, body: [mapping(1, [equivalent])] },
    ])
    renderWithProviders(<MappingView workspaceId="w1" />)
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }))
    const editor = await screen.findByTestId('mapping-editor')
    const field = within(editor).getByLabelText('Row 1: field')
    await waitFor(() => expect(within(field).getAllByRole('option')).toHaveLength(5))
    fireEvent.change(field, { target: { value: 'Gender' } })
    fireEvent.change(within(editor).getByLabelText('Row 1: value'), {
      target: { value: 'http://www.wikidata.org/entity/{gender_qid}' },
    })
    fireEvent.change(within(editor).getByLabelText('Row 1: find by'), { target: { value: 'URL' } })
    fireEvent.change(within(editor).getByLabelText('Row 1: if there is none'), {
      target: { value: 'create' },
    })
    fireEvent.change(within(editor).getByLabelText('Row 1: new Label'), {
      target: { value: '{gender}' },
    })
    fireEvent.click(within(editor).getByRole('button', { name: 'Save as new version' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      schema_name: 'Person',
      rows: [
        {
          field: 'Gender',
          value: 'http://www.wikidata.org/entity/{gender_qid}',
          if_set: 'keep',
          if_empty: 'skip',
          find_by: 'URL',
          if_none: 'create',
          create: { Label: '{gender}' },
        },
      ],
    })
  })

  it('sets a whole part’s fields, and those that pick the part the record has', async () => {
    const identifier = {
      name: 'Identifier',
      type: 'relation',
      part_of_the_record: ['Identifier'],
      fields: [
        { name: 'Identifier', type: 'text' },
        {
          name: 'Identifier Type',
          type: 'relation',
          column: 'Identifier · Identifier Type',
          links_to: ['Identifier Types'],
        },
      ],
    }
    const { calls } = mockApi([
      {
        path: '/api/neowiki/schemas/Person',
        body: { ...shape, properties: [...shape.properties, identifier] },
      },
      { method: 'POST', path: BASE, status: 201, body: mapping(2, [equivalent]) },
      { path: BASE, body: [mapping(1, [equivalent])] },
    ])
    renderWithProviders(<MappingView workspaceId="w1" />)
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }))
    const editor = await screen.findByTestId('mapping-editor')
    const field = within(editor).getByLabelText('Row 1: field')
    await waitFor(() =>
      expect(within(field).getByRole('option', { name: 'Identifier (a whole part)' })).toBeTruthy(),
    )
    fireEvent.change(field, { target: { value: 'part:Identifier' } })
    expect(within(editor).queryByLabelText('Row 1: value')).not.toBeInTheDocument()
    fireEvent.change(within(editor).getByLabelText('Row 1: Identifier'), {
      target: { value: '{viaf}' },
    })
    fireEvent.change(within(editor).getByLabelText('Row 1: Identifier Type'), {
      target: { value: 'VIAF' },
    })
    fireEvent.click(within(editor).getByLabelText('Row 1: pick the part by Identifier Type'))
    fireEvent.click(within(editor).getByRole('button', { name: 'Save as new version' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      schema_name: 'Person',
      rows: [
        {
          field: 'Identifier',
          value: '',
          if_set: 'keep',
          if_empty: 'skip',
          fields: { Identifier: '{viaf}', 'Identifier Type': 'VIAF' },
          match: ['Identifier Type'],
        },
      ],
    })
  })

  it('shows why NeoWiki refused a version', async () => {
    mockApi([
      { path: '/api/neowiki/schemas/Person', body: shape },
      {
        method: 'POST',
        path: BASE,
        status: 422,
        body: { detail: "row 1 (Born): Person has no field 'Born'" },
      },
      { path: BASE, body: [mapping(1, [{ ...equivalent, field: 'Born' }])] },
    ])
    renderWithProviders(<MappingView workspaceId="w1" />)
    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Save as new version' }))
    expect(await screen.findByText("row 1 (Born): Person has no field 'Born'")).toBeInTheDocument()
  })

  it('starts one for a Schema the workspace has records of', async () => {
    mockApi([
      { path: '/api/neowiki/schemas/Person', body: shape },
      { path: '/api/workspaces/w1/files', body: [file] },
      { path: BASE, body: [] },
    ])
    renderWithProviders(<MappingView workspaceId="w1" />)
    expect(await screen.findByText('No mapping yet')).toBeInTheDocument()
    fireEvent.click(await screen.findByRole('button', { name: 'Start a mapping' }))
    const editor = await screen.findByTestId('mapping-editor')
    expect(editor).toHaveTextContent('Mapping for Person')
    expect(within(editor).getByLabelText('Row 1: field')).toBeInTheDocument()
  })
})
