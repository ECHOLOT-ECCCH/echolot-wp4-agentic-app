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
const ENTITY = 'http://www.wikidata.org/entity/{value}'
const EQUIVALENT = { property: 'Equivalent', column: 'top_qid', template: ENTITY, replace: false }
const BASE = '/api/workspaces/w1/runs/r1'

const origin = {
  wiki: WIKI,
  schema: 'Person',
  account: 'Ana@bot',
  imported_at: '2026-12-03T10:00:00+00:00',
  count: 2,
  complete: true,
  schema_definition: {
    propertyDefinitions: {
      Name: { type: 'relation', targetSchemas: ['Name'] },
      Description: { type: 'text' },
      Equivalent: { type: 'url', required: { value: true, severity: 'warning' } },
    },
  },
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
  meta: { format: 'jsonl', record_count: 2, columns: ['_neowiki', 'label'], ...meta },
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
  input_columns: ['label'],
  // the QID column is not the first: it is chosen by its name
  output_columns: ['verdict', 'top_qid'],
  rows: [0, 1].map((row) => ({
    row,
    status: 'ok',
    error: null,
    ms: 5,
    input: { label: `Person ${row}` },
    output: { verdict: 'new', top_qid: `Q${row + 1}` },
  })),
}

const optionTexts = (select: HTMLElement) =>
  within(select)
    .getAllByRole('option')
    .map((o) => o.textContent)

const preview = (counts: Record<string, number>) => ({
  wiki: WIKI,
  schema_name: 'Person',
  property: 'Equivalent',
  property_type: 'url',
  total: 2,
  counts,
  examples: [
    {
      row: 1,
      subject: 's1aaaaaaaaaaaaaa',
      page_id: 2,
      title: 'Pío Baroja',
      value: 'http://www.wikidata.org/entity/Q220980',
      imported: null,
      outcome: 'write',
      reason: '',
      violations: [],
      diff_url: null,
    },
    {
      row: 0,
      subject: 's1bbbbbbbbbbbbbb',
      page_id: 1,
      title: 'Miguel de Unamuno',
      value: 'http://www.wikidata.org/entity/Q185085',
      imported: 'http://www.wikidata.org/entity/Q185085',
      outcome: 'same',
      reason: 'NeoWiki already has this value',
      violations: [],
      diff_url: null,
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
  mapping: EQUIVALENT,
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
  options: { account?: boolean; meta?: Record<string, unknown>; rows?: unknown } = {},
) {
  const account = options.account === false ? null : { username: 'Ana@bot', updated_at: '' }
  return mockApi([
    ...first,
    { path: `${BASE}/rows`, body: options.rows ?? rows },
    { path: BASE, body: run },
    { path: '/api/workspaces/w1/files', body: [inputFile(options.meta)] },
    { path: '/api/neowiki', body: { enabled: true, url: WIKI, account } },
  ])
}

/** Preview needs a column, so it waits for the run's output columns. */
async function clickPreview(section: HTMLElement) {
  const button = within(section).getByRole('button', { name: 'Preview' })
  await waitFor(() => expect(button).toBeEnabled())
  fireEvent.click(button)
}

async function openSection() {
  const toggle = await screen.findByRole('button', { name: 'Write back to NeoWiki' })
  expect(toggle).toHaveAttribute('aria-expanded', 'false')
  fireEvent.click(toggle)
  return screen.getByRole('region', { name: 'Write back to NeoWiki' })
}

describe('RunView: write back to NeoWiki', () => {
  it('is offered only for a run over records from NeoWiki', async () => {
    api([{ path: `${BASE}/neowiki/writes`, body: [] }], { meta: {} })
    renderWithProviders(<RunView workspaceId="w1" runId="r1" />)
    expect(await screen.findByText('Person 0')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Write back to NeoWiki' })).not.toBeInTheDocument()
  })

  it('sets the property, the column the value comes from, and the template', async () => {
    api([{ path: `${BASE}/neowiki/writes`, body: [] }])
    renderWithProviders(<RunView workspaceId="w1" runId="r1" />)
    expect(await screen.findByText('Person 0')).toBeInTheDocument()
    const section = await openSection()

    const property = within(section).getByLabelText('Property')
    // only the types a write-back can set: not the relation
    expect(optionTexts(property)).toEqual(['Description (text)', 'Equivalent (url)'])
    expect(property).toHaveValue('Equivalent')
    // the first output column whose name says QID, else the first one
    const column = within(section).getByLabelText('Value from')
    expect(optionTexts(column)).toEqual(['verdict', 'top_qid'])
    expect(column).toHaveValue('top_qid')
    const template = within(section).getByLabelText('Template')
    expect(template).toHaveValue(ENTITY)
    expect(
      within(section).getByText(
        "{value} is the column's value, e.g. http://www.wikidata.org/entity/{value} for a QID",
      ),
    ).toBeInTheDocument()

    fireEvent.change(column, { target: { value: 'verdict' } })
    expect(template).toHaveValue('{value}')
    fireEvent.change(column, { target: { value: 'top_qid' } })
    expect(template).toHaveValue(ENTITY)
    fireEvent.change(property, { target: { value: 'Description' } })
    expect(template).toHaveValue('{value}')
    expect(within(section).getByLabelText('replace values NeoWiki already has')).not.toBeChecked()
    expect(within(section).queryByLabelText('Source')).not.toBeInTheDocument()
  })

  it('needs an output column to take the values from', async () => {
    api([{ path: `${BASE}/neowiki/writes`, body: [] }], {
      rows: { ...rows, output_columns: [], rows: [] },
    })
    renderWithProviders(<RunView workspaceId="w1" runId="r1" />)
    const section = await openSection()
    const column = within(section).getByLabelText('Value from')
    expect(column).toBeDisabled()
    expect(optionTexts(column)).toEqual(['no output column'])
    expect(within(section).getByRole('button', { name: 'Preview' })).toBeDisabled()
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
    expect(result).toHaveTextContent('2 records: 1 to write · 1 already so')
    const examples = within(result).getAllByRole('row').slice(1)
    expect(examples.map((tr) => within(tr).getAllByRole('cell')[0]!.textContent)).toEqual([
      'Pío Baroja',
      'Miguel de Unamuno',
    ])
    expect(within(examples[0]!).getByRole('link')).toHaveAttribute(
      'href',
      'http://www.wikidata.org/entity/Q220980',
    )
    expect(examples[1]).toHaveTextContent('already so')
    expect(examples[1]).toHaveTextContent('NeoWiki already has this value')
    expect(calls.find((c) => c.url === `${BASE}/neowiki/preview`)!.body).toEqual(EQUIVALENT)

    // the question names the wiki, the Schema and the property; no means nothing is written
    const write = within(section).getByRole('button', { name: 'Write 1 value to NeoWiki' })
    fireEvent.click(write)
    expect(confirm).toHaveBeenCalledTimes(1)
    const question = String((confirm.mock.calls[0] as unknown[])[0])
    expect(question).toContain(WIKI)
    expect(question).toContain('Schema Person')
    expect(question).toContain('property Equivalent')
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
    // the report joins the file list when the write-back ends
    await waitFor(() => expect(fileLists()).toBeGreaterThan(before))
    const started = calls.find((c) => c.method === 'POST' && c.url === `${BASE}/neowiki/writes`)
    expect(started!.body).toEqual(EQUIVALENT)
    // the preview made way for the write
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
    // the progress shows while the section is folded
    expect(await screen.findByText('writing 5 / 20')).toBeInTheDocument()
    const section = await openSection()
    expect(within(section).getByText('Writing Equivalent to NeoWiki…')).toBeInTheDocument()
    expect(within(section).getByText('5 / 20')).toBeInTheDocument()
    expect(within(section).getByText('3 written · 2 already so')).toBeInTheDocument()

    const earlier = within(section).getAllByRole('listitem')
    expect(earlier).toHaveLength(2)
    expect(earlier[0]).toHaveTextContent('done')
    expect(earlier[0]).toHaveTextContent('12 written · 8 already so')
    expect(earlier[1]).toHaveTextContent('failed')
    expect(earlier[1]).toHaveTextContent('Interrupted: the app restarted')

    // a second write-back waits for the first
    await clickPreview(section)
    expect(
      await within(section).findByRole('button', { name: 'Write 1 value to NeoWiki' }),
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
      await within(section).findByRole('button', { name: 'Write 0 values to NeoWiki' }),
    ).toBeDisabled()
  })

  it("shows the server's answer when a preview is refused", async () => {
    const { calls } = api([
      { path: `${BASE}/neowiki/writes`, body: [] },
      {
        method: 'POST',
        path: `${BASE}/neowiki/preview`,
        status: 409,
        body: { detail: "The template needs {value} where the column's value goes" },
      },
    ])
    renderWithProviders(<RunView workspaceId="w1" runId="r1" />)
    const section = await openSection()
    fireEvent.change(within(section).getByLabelText('Template'), {
      target: { value: 'http://www.wikidata.org/entity/' },
    })
    await clickPreview(section)
    expect(
      await within(section).findByText("The template needs {value} where the column's value goes"),
    ).toBeInTheDocument()
    expect(calls.find((c) => c.url === `${BASE}/neowiki/preview`)!.body).toEqual({
      ...EQUIVALENT,
      template: 'http://www.wikidata.org/entity/',
    })
    expect(within(section).queryByRole('button', { name: /^Write \d/ })).not.toBeInTheDocument()
  })
})
