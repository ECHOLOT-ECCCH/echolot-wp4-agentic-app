import { screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { NeoWikiWriteBackArgs, ServiceCallArgs, SubmitRunArgs } from '@/features/chat/runCards'
import { mockApi, renderWithProviders } from '@/test/utils'

afterEach(() => vi.unstubAllGlobals())

const file = {
  id: 'f1',
  workspace_id: 'w1',
  kind: 'input',
  name: 'people.csv',
  size: 10,
  sha256: null,
  mime: 'text/csv',
  meta: { format: 'csv', record_count: 1234, columns: ['name'] },
  created_at: '',
}
const script = (version: number, services: string[]) => ({
  id: `s${version}`,
  version,
  note: null,
  author: 'agent',
  services,
  sha256: '',
  created_at: '',
})

describe('SubmitRunArgs', () => {
  it('says what the user approves: purpose, records, script and services', async () => {
    mockApi([
      { path: '/api/workspaces/w1/files', body: [file] },
      { path: '/api/workspaces/w1/scripts', body: [script(3, ['echolot', 'wikidata'])] },
    ])
    renderWithProviders(
      <SubmitRunArgs
        workspaceId="w1"
        argsText={JSON.stringify({ file_id: 'f1', purpose: 'Try 20 people', limit: 20 })}
      />,
    )
    expect(screen.getByText('Try 20 people')).toBeInTheDocument()
    expect(
      await screen.findByText(/Runs script v3 on the first 20 records of people\.csv/),
    ).toBeInTheDocument()
    expect(screen.getByText('echolot')).toBeInTheDocument()
    expect(screen.getByText('wikidata')).toBeInTheDocument()
  })

  it('names a full run', async () => {
    mockApi([
      { path: '/api/workspaces/w1/files', body: [file] },
      { path: '/api/workspaces/w1/scripts', body: [script(1, [])] },
    ])
    renderWithProviders(
      <SubmitRunArgs
        workspaceId="w1"
        argsText={JSON.stringify({ file_id: 'f1', purpose: 'All' })}
      />,
    )
    expect(await screen.findByText(/on all 1,234 records of people\.csv/)).toBeInTheDocument()
    expect(await screen.findByText(/no services/)).toBeInTheDocument()
  })
})

describe('ServiceCallArgs', () => {
  it('shows the exact request the user approves', () => {
    renderWithProviders(
      <ServiceCallArgs
        argsText={JSON.stringify({
          service: 'echolot',
          path: '/wikidata/statements',
          purpose: 'See what Wikidata holds for Chillida',
          body: { ids: ['Q156736'], properties: ['P569'] },
        })}
      />,
    )
    expect(screen.getByText('See what Wikidata holds for Chillida')).toBeInTheDocument()
    expect(screen.getByText('echolot')).toBeInTheDocument()
    expect(screen.getByText('POST /wikidata/statements')).toBeInTheDocument()
    expect(screen.getByText(/"Q156736"/)).toBeInTheDocument()
  })

  it('shows a GET with its query and no body', () => {
    renderWithProviders(
      <ServiceCallArgs
        argsText={JSON.stringify({
          service: 'echolot',
          path: '/reconcile',
          method: 'GET',
          params: { algorithm: 'rule_based' },
          purpose: 'x',
        })}
      />,
    )
    expect(screen.getByText('GET /reconcile?algorithm=rule_based')).toBeInTheDocument()
    expect(screen.getByTestId('service-call-args').querySelector('pre')).toBeNull()
  })
})

describe('NeoWikiWriteBackArgs', () => {
  const WIKI = 'https://wiki.example.org'
  const RUN = '6f1c9a52-0d7e-4b8a-9a43-2f9a7c1e5b10'
  const PREVIEW = `/api/workspaces/w1/runs/${RUN}/neowiki/preview`
  const args = {
    run_id: RUN,
    property: 'Equivalent',
    column: 'top_qid',
    purpose: 'Add the Wikidata links you chose',
    template: 'http://www.wikidata.org/entity/{value}',
  }
  const example = (row: number, outcome: string, reason = '') => ({
    row,
    subject: `s${row}`,
    page_id: row,
    title: `Person ${row}`,
    value: `http://www.wikidata.org/entity/Q${row + 1}`,
    imported: null,
    outcome,
    reason,
    violations: [],
    diff_url: null,
  })
  const preview = {
    wiki: WIKI,
    schema_name: 'Person',
    property: 'Equivalent',
    property_type: 'url',
    total: 7,
    counts: { write: 5, same: 2 },
    examples: [
      ...[0, 1, 2, 3, 4].map((row) => example(row, 'write')),
      example(5, 'same', 'NeoWiki already has this value'),
    ],
  }
  const status = { path: '/api/neowiki', body: { enabled: true, url: WIKI, account: null } }

  it('shows what the write would do while it waits for the decision', async () => {
    const { calls } = mockApi([{ method: 'POST', path: PREVIEW, body: preview }, status])
    renderWithProviders(
      <NeoWikiWriteBackArgs workspaceId="w1" argsText={JSON.stringify(args)} awaitingDecision />,
    )
    expect(screen.getByText('Add the Wikidata links you chose')).toBeInTheDocument()
    expect(
      await screen.findByText(/Writes Equivalent to NeoWiki at https:\/\/wiki\.example\.org/),
    ).toBeInTheDocument()
    expect(screen.getByText(/The value from column top_qid, as/)).toHaveTextContent(
      'The value from column top_qid, as http://www.wikidata.org/entity/{value}.',
    )

    const shown = await screen.findByTestId('neowiki-write-back-preview')
    expect(shown).toHaveTextContent(
      'Schema Person, property Equivalent (url): 7 records: 5 to write · 2 already so.',
    )
    const rows = within(shown).getAllByRole('row')
    expect(rows).toHaveLength(6) // the header and five examples
    expect(rows[1]).toHaveTextContent('Person 0')
    expect(rows[1]).toHaveTextContent('to write')
    expect(within(rows[1]!).getByRole('link')).toHaveAttribute(
      'href',
      'http://www.wikidata.org/entity/Q1',
    )
    expect(screen.queryByText('Person 5')).not.toBeInTheDocument()
    // the tool's arguments as the agent gave them; run_id goes in the path
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      property: 'Equivalent',
      column: 'top_qid',
      template: 'http://www.wikidata.org/entity/{value}',
    })
  })

  it("shows the server's reason when there is no preview", async () => {
    mockApi([
      {
        method: 'POST',
        path: PREVIEW,
        status: 409,
        body: { detail: "This run's input did not come from NeoWiki" },
      },
      status,
    ])
    renderWithProviders(
      <NeoWikiWriteBackArgs
        workspaceId="w1"
        argsText={JSON.stringify({ ...args, column: 'qid', replace: true })}
        awaitingDecision
      />,
    )
    expect(
      await screen.findByText("No preview: This run's input did not come from NeoWiki"),
    ).toBeInTheDocument()
    expect(screen.getByText(/You can still decide/)).toBeInTheDocument()
    expect(screen.getByText(/The value from column qid, as/)).toHaveTextContent(
      'It replaces values NeoWiki already has.',
    )
  })

  it('asks for no preview once the user has decided', async () => {
    const { calls } = mockApi([{ method: 'POST', path: PREVIEW, body: preview }, status])
    renderWithProviders(<NeoWikiWriteBackArgs workspaceId="w1" argsText={JSON.stringify(args)} />)
    expect(
      await screen.findByText(/to NeoWiki at https:\/\/wiki\.example\.org/),
    ).toBeInTheDocument()
    expect(screen.getByText('Add the Wikidata links you chose')).toBeInTheDocument()
    expect(screen.queryByTestId('neowiki-write-back-preview')).not.toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('makes no request for a run ID that is not one', () => {
    const { calls } = mockApi([status])
    renderWithProviders(
      <NeoWikiWriteBackArgs
        workspaceId="w1"
        argsText={JSON.stringify({ ...args, run_id: '../files/neowiki' })}
        awaitingDecision
      />,
    )
    expect(screen.getByText(/No preview: the call names no valid run/)).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })
})
