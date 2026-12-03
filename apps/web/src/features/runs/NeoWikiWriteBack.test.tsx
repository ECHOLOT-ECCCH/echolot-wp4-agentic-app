import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { mockApi, renderWithProviders } from '@/test/utils'
import { usePreview } from '@/lib/uiActions'

vi.mock('@tanstack/react-router', async () => {
  const actual =
    await vi.importActual<typeof import('@tanstack/react-router')>('@tanstack/react-router')
  return {
    ...actual,
    Link: ({ children, ...rest }: { children?: React.ReactNode; to?: string }) => (
      <a href={rest.to ?? '#'}>{children}</a>
    ),
  }
})

import { RunView } from '@/features/runs/RunView'

afterEach(() => {
  vi.unstubAllGlobals()
  usePreview.getState().clear()
})

const WIKI = 'https://wiki.example.org'
const ENTITY = 'http://www.wikidata.org/entity/{qid}'
const BASE = '/api/workspaces/w1/runs/r1'
const EQUIVALENT = { field: 'Equivalent', value: ENTITY, if_set: 'keep', if_empty: 'skip' }

const origin = {
  wiki: WIKI,
  schema: 'Person',
  account: 'Ana@bot',
  imported_at: '2026-12-03T10:00:00+00:00',
  count: 2,
  complete: true,
  records: 'tree',
  subject_url: `${WIKI}/wiki/Special:Subject/{id}`,
  check: { records_wanting: 1, violations: [] },
}

const inputFile = (meta: Record<string, unknown> = { neowiki: origin }) => ({
  id: 'f1',
  workspace_id: 'w1',
  kind: 'input',
  name: 'neowiki-person.jsonl',
  size: 100,
  sha256: null,
  mime: 'application/x-ndjson',
  meta: { format: 'jsonl', record_count: 2, columns: ['_neowiki', 'Label'], ...meta },
  created_at: '',
})

const run = {
  id: 'r1',
  workspace_id: 'w1',
  script_version: 1,
  services: ['echolot'],
  input_file_id: 'f1',
  input_file_name: 'neowiki-person.jsonl',
  parent_run_id: null,
  record_limit: null,
  selected_rows: null,
  concurrency: 4,
  script_params: {},
  purpose: 'All records',
  status: 'done',
  executor: 'local',
  progress: { done: 2, total: 2, ok: 2, error: 0 },
  counts: { total: 2, ok: 2, error: 0 },
  result_file_id: 'res1',
  error: null,
  submitted_by: 'user',
  created_at: '2026-12-03T10:30:00Z',
  started_at: '2026-12-03T10:30:01Z',
  finished_at: '2026-12-03T10:30:05Z',
}

const rows = {
  total: 2,
  offset: 0,
  run_status: 'done',
  input_columns: ['Label'],
  output_columns: ['verdict', 'qid'],
  rows: [0, 1].map((row) => ({
    row,
    status: 'ok',
    error: null,
    ms: 5,
    input: { Label: `Person ${row}` },
    output: { verdict: 'new', qid: `Q${row + 1}` },
  })),
}

const mapping = (version: number, over: Record<string, unknown> = {}) => ({
  id: `m${version}`,
  version,
  schema_name: 'Person',
  rows: [EQUIVALENT],
  note: null,
  author: 'agent',
  created_at: '2026-12-03T10:40:00Z',
  ...over,
})

const change = (over: Record<string, unknown>) => ({
  row: 1,
  rule: 0,
  field: 'Equivalent',
  title: 'Pío Baroja',
  record_url: `${WIKI}/wiki/Special:Subject/sBaroja`,
  page_id: 2,
  subject: 'sBaroja',
  schema_name: 'Person',
  property: 'Equivalent',
  before: [],
  after: ['http://www.wikidata.org/entity/Q220980'],
  outcome: 'write',
  reason: '',
  violations: [],
  diff_url: null,
  ...over,
})

const preview = (counts: Record<string, number>, version = 2) => ({
  wiki: WIKI,
  schema_name: 'Person',
  mapping_version: version,
  rows: [EQUIVALENT],
  records: 2,
  changes: 2,
  counts,
  rules: [{ field: 'Equivalent', counts }],
  examples: [
    {
      row: 1,
      title: 'Pío Baroja',
      record_url: `${WIKI}/wiki/Special:Subject/sBaroja`,
      changes: [change({})],
      record: { Label: 'Pío Baroja', _neowiki: { subject: 'sBaroja', schema: 'Person' } },
    },
    {
      row: 0,
      title: 'Miguel de Unamuno',
      record_url: null,
      changes: [
        change({
          row: 0,
          title: 'Miguel de Unamuno',
          subject: 'sUnamuno',
          before: ['http://www.wikidata.org/entity/Q185085'],
          after: ['http://www.wikidata.org/entity/Q185085'],
          outcome: 'same',
          reason: 'NeoWiki has this value',
        }),
      ],
      record: {
        Label: 'Miguel de Unamuno',
        Equivalent: 'http://www.wikidata.org/entity/Q185085',
        _neowiki: { subject: 'sUnamuno', schema: 'Person' },
      },
    },
  ],
})

const writeback = (over: Record<string, unknown>) => ({
  id: 'wb1',
  run_id: 'r1',
  status: 'running',
  total: 2,
  done: 0,
  counts: {},
  mapping: { version: 2, schema_name: 'Person', rows: [EQUIVALENT] },
  report_file_id: null,
  error: null,
  created_at: '2026-12-03T11:00:00Z',
  finished_at: null,
  ...over,
})

type Route = Parameters<typeof mockApi>[0][number]

/** The routes of a run over a NeoWiki file; `first` before them, the more specific paths. */
function api(
  first: Route[],
  options: {
    account?: boolean
    meta?: Record<string, unknown>
    mappings?: unknown[]
  } = {},
) {
  const account = options.account === false ? null : { username: 'Ana@bot', updated_at: '' }
  return mockApi([
    ...first,
    { path: `${BASE}/rows`, body: rows },
    { path: BASE, body: run },
    { path: '/api/workspaces/w1/files', body: [inputFile(options.meta)] },
    {
      path: '/api/workspaces/w1/neowiki/mappings',
      body: options.mappings ?? [mapping(2), mapping(1)],
    },
    { path: '/api/neowiki', body: { enabled: true, url: WIKI, account } },
  ])
}

async function openSection() {
  const toggle = await screen.findByRole('button', { name: 'Write back to NeoWiki' })
  expect(toggle).toHaveAttribute('aria-expanded', 'false')
  fireEvent.click(toggle)
  return screen.getByRole('region', { name: 'Write back to NeoWiki' })
}

async function clickPreview(section: HTMLElement) {
  fireEvent.click(await within(section).findByRole('button', { name: 'Preview' }))
}

describe('RunView: write back to NeoWiki', () => {
  it('is offered only for a run over records from NeoWiki', async () => {
    api([{ path: `${BASE}/neowiki/writes`, body: [] }], { meta: {} })
    renderWithProviders(<RunView workspaceId="w1" runId="r1" />)
    expect(await screen.findByText('Person 0')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Write back to NeoWiki' })).not.toBeInTheDocument()
  })

  it('follows the latest version of the mapping, or the one chosen', async () => {
    api([{ path: `${BASE}/neowiki/writes`, body: [] }])
    renderWithProviders(<RunView workspaceId="w1" runId="r1" />)
    const section = await openSection()
    const version = await within(section).findByLabelText('Mapping')
    expect(
      within(version)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['v2 · Person · latest', 'v1 · Person'])
    expect(version).toHaveValue('2')
    expect(section).toHaveTextContent('Equivalent')
    fireEvent.click(within(section).getByRole('button', { name: 'Open' }))
    expect(usePreview.getState().target).toEqual({ kind: 'mapping', version: 2 })
  })

  it('asks for a mapping when there is none', async () => {
    api([{ path: `${BASE}/neowiki/writes`, body: [] }], { mappings: [] })
    renderWithProviders(<RunView workspaceId="w1" runId="r1" />)
    const section = await openSection()
    expect(await within(section).findByText(/No mapping yet/)).toBeInTheDocument()
    fireEvent.click(within(section).getByRole('button', { name: 'Open the Mapping' }))
    expect(usePreview.getState().target).toEqual({ kind: 'mapping' })
  })

  it('previews, writes after a confirmation, and follows the write to its report', async () => {
    const confirm = vi.fn(() => false)
    vi.stubGlobal('confirm', confirm)
    const { calls } = api([
      {
        path: `${BASE}/neowiki/writes/wb1`,
        body: writeback({
          status: 'done',
          done: 2,
          counts: { written: 1, same: 1 },
          report_file_id: 'rep1',
          finished_at: '2026-12-03T11:00:05Z',
        }),
      },
      { method: 'POST', path: `${BASE}/neowiki/writes`, status: 202, body: writeback({}) },
      { path: `${BASE}/neowiki/writes`, body: [] },
      { method: 'POST', path: `${BASE}/neowiki/preview`, body: preview({ write: 1, same: 1 }) },
    ])
    renderWithProviders(<RunView workspaceId="w1" runId="r1" />)
    const section = await openSection()
    await clickPreview(section)

    const result = await within(section).findByTestId('neowiki-preview')
    expect(result).toHaveTextContent('2 records, 2 changes: 1 to write · 1 already so')
    expect(result).toHaveTextContent('Equivalent: 1 to write · 1 already so')
    const examples = within(result).getAllByTestId('neowiki-example')
    expect(examples.map((e) => e.textContent)).toEqual([
      'Pío BarojaEquivalent: to write',
      'Miguel de UnamunoEquivalent: already so',
    ])
    // a record opens as a tree with its change where it lands
    fireEvent.click(within(examples[0]!).getByRole('button'))
    const marked = within(examples[0]!).getByTestId('record-change')
    expect(marked).toHaveTextContent('http://www.wikidata.org/entity/Q220980')
    expect(marked).toHaveTextContent('to write')
    expect(calls.find((c) => c.url === `${BASE}/neowiki/preview`)!.body).toEqual({
      mapping_version: 2,
    })

    // the question names the wiki, the mapping's version and the counts; no writes nothing
    const write = within(section).getByRole('button', { name: 'Write 1 change to NeoWiki' })
    fireEvent.click(write)
    expect(confirm).toHaveBeenCalledTimes(1)
    const question = String((confirm.mock.calls[0] as unknown[])[0])
    expect(question).toContain(WIKI)
    expect(question).toContain('mapping version 2: 1 to write · 1 already so')
    expect(calls.some((c) => c.method === 'POST' && c.url === `${BASE}/neowiki/writes`)).toBe(false)

    const fileLists = () =>
      calls.filter((c) => c.method === 'GET' && c.url === '/api/workspaces/w1/files').length
    const before = fileLists()
    confirm.mockReturnValue(true)
    fireEvent.click(write)
    await waitFor(() =>
      expect(within(section).getByTestId('neowiki-write')).toHaveTextContent(
        'Written to NeoWiki: 1 written · 1 already so',
      ),
    )
    await waitFor(() => expect(fileLists()).toBeGreaterThan(before))
    const started = calls.find((c) => c.method === 'POST' && c.url === `${BASE}/neowiki/writes`)
    expect(started!.body).toEqual({ mapping_version: 2 })
    expect(within(section).queryByTestId('neowiki-preview')).not.toBeInTheDocument()

    fireEvent.click(within(section).getByRole('button', { name: 'Open the report' }))
    expect(usePreview.getState().target).toEqual({ kind: 'file', fileId: 'rep1' })
  })

  it('follows a write-back still running and lists the earlier ones', async () => {
    api([
      {
        path: `${BASE}/neowiki/writes/wb2`,
        body: writeback({ id: 'wb2', total: 20, done: 5, counts: { written: 3, same: 2 } }),
      },
      {
        path: `${BASE}/neowiki/writes`,
        body: [
          writeback({ id: 'wb2', total: 20, done: 5 }),
          writeback({
            id: 'wb1',
            status: 'done',
            total: 20,
            done: 20,
            counts: { written: 12, same: 8 },
            report_file_id: 'rep1',
            created_at: '2026-12-02T11:00:00Z',
          }),
          writeback({
            id: 'wb0',
            status: 'failed',
            error: 'Interrupted: the app restarted',
            created_at: '2026-12-01T11:00:00Z',
          }),
        ],
      },
      { method: 'POST', path: `${BASE}/neowiki/preview`, body: preview({ write: 1, same: 1 }) },
    ])
    renderWithProviders(<RunView workspaceId="w1" runId="r1" />)
    expect(await screen.findByText('writing 5 / 20')).toBeInTheDocument()
    const section = await openSection()
    expect(
      within(section).getByText('Writing to NeoWiki by mapping version 2…'),
    ).toBeInTheDocument()
    expect(within(section).getByText('5 / 20')).toBeInTheDocument()
    expect(within(section).getByText('3 written · 2 already so')).toBeInTheDocument()

    const earlier = within(section)
      .getAllByRole('listitem')
      .filter((li) => li.textContent?.includes('mapping v'))
    expect(earlier).toHaveLength(2)
    expect(earlier[0]).toHaveTextContent('done')
    expect(earlier[0]).toHaveTextContent('12 written · 8 already so')
    expect(earlier[1]).toHaveTextContent('failed')
    expect(earlier[1]).toHaveTextContent('Interrupted: the app restarted')

    // a second write-back waits for the first
    await clickPreview(section)
    expect(
      await within(section).findByRole('button', { name: 'Write 1 change to NeoWiki' }),
    ).toBeDisabled()

    fireEvent.click(within(earlier[0]!).getByRole('button', { name: /Open the report of/ }))
    expect(usePreview.getState().target).toEqual({ kind: 'file', fileId: 'rep1' })
  })

  it('needs the bot password to write, and something to write', async () => {
    api(
      [
        { path: `${BASE}/neowiki/writes`, body: [] },
        { method: 'POST', path: `${BASE}/neowiki/preview`, body: preview({ same: 2 }) },
      ],
      { account: false },
    )
    renderWithProviders(<RunView workspaceId="w1" runId="r1" />)
    const section = await openSection()
    expect(
      await within(section).findByText(/To write, add your NeoWiki bot password/),
    ).toBeVisible()
    expect(within(section).getByRole('link', { name: 'Settings → Keys' })).toHaveAttribute(
      'href',
      '/settings',
    )
    await clickPreview(section)
    expect(
      await within(section).findByRole('button', { name: 'Write 0 changes to NeoWiki' }),
    ).toBeDisabled()
  })

  it("shows the server's answer when a preview is refused", async () => {
    api([
      { path: `${BASE}/neowiki/writes`, body: [] },
      {
        method: 'POST',
        path: `${BASE}/neowiki/preview`,
        status: 409,
        body: { detail: 'no output column or field named {qdi}' },
      },
    ])
    renderWithProviders(<RunView workspaceId="w1" runId="r1" />)
    const section = await openSection()
    await clickPreview(section)
    expect(
      await within(section).findByText('no output column or field named {qdi}'),
    ).toBeInTheDocument()
  })
})
