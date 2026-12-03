import { fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { NeoWikiSection } from '@/features/settings/NeoWikiSection'
import { mockApi, renderWithProviders } from '@/test/utils'

afterEach(() => vi.unstubAllGlobals())

const WIKI = 'https://wiki.example.org'
const PASSWORD = 'bot-password-0123456789'

const account = (lastUsed: string | null = '2026-12-03T10:00:00Z') => ({
  username: 'Ana@bot',
  updated_at: '2026-12-03T09:00:00Z',
  last_used_at: lastUsed,
})

describe('NeoWikiSection', () => {
  it('says when the server has no NeoWiki', async () => {
    mockApi([{ path: '/api/neowiki', body: { enabled: false, url: null, account: null } }])
    renderWithProviders(<NeoWikiSection />)
    expect(await screen.findByText('NeoWiki is not set up on this server.')).toBeInTheDocument()
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()
  })

  it("signs in before storing the bot password, and shows NeoWiki's refusal", async () => {
    const { calls } = mockApi([
      {
        method: 'PUT',
        path: '/api/me/neowiki-account',
        status: 400,
        body: { detail: 'Incorrect username or password entered. Please try again.' },
      },
      { path: '/api/neowiki', body: { enabled: true, url: WIKI, account: null } },
    ])
    renderWithProviders(<NeoWikiSection />)
    expect(await screen.findByText('No bot password yet')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: WIKI })).toHaveAttribute('href', WIKI)
    expect(screen.getByRole('link', { name: /Special:BotPasswords/ })).toHaveAttribute(
      'href',
      `${WIKI}/index.php/Special:BotPasswords`,
    )
    expect(screen.getByText(/High-volume \(bot\) access/)).toBeInTheDocument()

    const save = screen.getByRole('button', { name: 'Save' })
    expect(save).toBeDisabled()
    fireEvent.change(screen.getByLabelText('User name'), { target: { value: ' Ana@bot ' } })
    const password = screen.getByLabelText('Password')
    expect(password).toHaveAttribute('type', 'password')
    fireEvent.change(password, { target: { value: PASSWORD } })
    fireEvent.click(save)

    expect(
      await screen.findByText('Incorrect username or password entered. Please try again.'),
    ).toBeInTheDocument()
    const put = calls.find((c) => c.method === 'PUT')!
    expect(put.body).toEqual({ username: 'Ana@bot', password: PASSWORD })
    expect(screen.queryByText(PASSWORD)).not.toBeInTheDocument()
  })

  it('shows the account once NeoWiki accepted it, with the password field cleared', async () => {
    mockApi([
      { method: 'PUT', path: '/api/me/neowiki-account', body: account() },
      { path: '/api/neowiki', body: { enabled: true, url: WIKI, account: null } },
    ])
    renderWithProviders(<NeoWikiSection />)
    fireEvent.change(await screen.findByLabelText('User name'), { target: { value: 'Ana@bot' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: PASSWORD } })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    expect(await screen.findByText('Signed in as Ana@bot')).toBeInTheDocument()
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Replace' }))
    expect(screen.getByLabelText('Password')).toHaveValue('')
    expect(screen.getByLabelText('User name')).toHaveValue('Ana@bot')
    expect(screen.queryByText(PASSWORD)).not.toBeInTheDocument()
  })

  it('tests and removes a stored account', async () => {
    const { calls } = mockApi([
      { method: 'POST', path: '/api/me/neowiki-account/test', body: account() },
      { method: 'DELETE', path: '/api/me/neowiki-account', status: 204, body: null },
      { path: '/api/neowiki', body: { enabled: true, url: WIKI, account: account(null) } },
    ])
    renderWithProviders(<NeoWikiSection />)
    expect(await screen.findByText('Signed in as Ana@bot')).toBeInTheDocument()
    expect(screen.getByText('Not used yet')).toBeInTheDocument()
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Test' }))
    expect(await screen.findByText(/^Last used /)).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST' && c.url === '/api/me/neowiki-account/test')).toBe(
      true,
    )

    fireEvent.click(screen.getByRole('button', { name: 'Remove' }))
    expect(await screen.findByText('No bot password yet')).toBeInTheDocument()
    await waitFor(() =>
      expect(calls.some((c) => c.method === 'DELETE' && c.url === '/api/me/neowiki-account')).toBe(
        true,
      ),
    )
    expect(screen.getByLabelText('User name')).toHaveValue('')
  })
})
