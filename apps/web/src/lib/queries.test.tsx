import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { keys, useNeoWikiWrite, useRun } from '@/lib/queries'
import { mockApi } from '@/test/utils'

afterEach(() => vi.unstubAllGlobals())

describe('runs and files', () => {
  it('refetches the file list when a followed run finishes', async () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    queryClient.setQueryData(keys.run('w1', 'r1'), { id: 'r1', status: 'running' })
    queryClient.setQueryData(keys.files('w1'), [])
    mockApi([{ path: '/api/workspaces/w1/runs/r1', body: { id: 'r1', status: 'done' } }])
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    )
    const { result } = renderHook(() => useRun('w1', 'r1'), { wrapper })
    await waitFor(() => expect(result.current.data?.status).toBe('done'))
    expect(queryClient.getQueryState(keys.files('w1'))?.isInvalidated).toBe(true)
  })
})

describe('NeoWiki write-backs', () => {
  afterEach(() => vi.useRealTimers())

  it('follows a running write-back every two seconds, then shows its report', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    queryClient.setQueryData(keys.files('w1'), [])
    queryClient.setQueryData(keys.neowikiWrites('w1', 'r1'), [])
    // the route's answer changes while the hook follows it
    const write: { path: string; body: Record<string, unknown> } = {
      path: '/api/workspaces/w1/runs/r1/neowiki/writes/wb1',
      body: { id: 'wb1', status: 'running', done: 1, total: 2 },
    }
    const { calls } = mockApi([write])
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    )
    const { result } = renderHook(() => useNeoWikiWrite('w1', 'r1', 'wb1'), { wrapper })
    await waitFor(() => expect(result.current.data?.status).toBe('running'))
    expect(calls).toHaveLength(1)

    write.body = { id: 'wb1', status: 'done', done: 2, total: 2, report_file_id: 'rep1' }
    await vi.advanceTimersByTimeAsync(2000)
    await waitFor(() => expect(result.current.data?.status).toBe('done'))
    expect(calls).toHaveLength(2)
    expect(queryClient.getQueryState(keys.files('w1'))?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(keys.neowikiWrites('w1', 'r1'))?.isInvalidated).toBe(true)

    await vi.advanceTimersByTimeAsync(6000)
    expect(calls).toHaveLength(2) // an ended write-back is not asked again
  })
})
