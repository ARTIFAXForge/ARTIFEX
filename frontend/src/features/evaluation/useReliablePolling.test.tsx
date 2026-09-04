import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { useReliablePolling } from './useReliablePolling.ts'

type Result = { active: boolean; value: number }

afterEach(() => {
  vi.useRealTimers()
})

describe('useReliablePolling', () => {
  it('keeps the last good value through a transient error and then recovers', async () => {
    vi.useFakeTimers()
    const fetcher = vi.fn<() => Promise<Result>>()
      .mockResolvedValueOnce({ active: true, value: 1 })
      .mockRejectedValueOnce(new Error('temporary outage'))
      .mockResolvedValueOnce({ active: false, value: 2 })
    const { result } = renderHook(() => useReliablePolling({
      key: 'run-1',
      intervalMs: 100,
      fetcher: () => fetcher(),
      shouldPoll: (value) => value.active,
      describeError: (error) => (error as Error).message,
    }))

    await act(async () => Promise.resolve())
    expect(result.current.data).toEqual({ active: true, value: 1 })

    await act(async () => vi.advanceTimersByTimeAsync(100))
    expect(result.current.data).toEqual({ active: true, value: 1 })
    expect(result.current.error).toBe('temporary outage')

    await act(async () => vi.advanceTimersByTimeAsync(100))
    expect(result.current.data).toEqual({ active: false, value: 2 })
    expect(result.current.error).toBeNull()
    expect(fetcher).toHaveBeenCalledTimes(3)
  })

  it('pauses after four consecutive failures and manual retry restarts it', async () => {
    vi.useFakeTimers()
    const fetcher = vi.fn<() => Promise<Result>>()
      .mockResolvedValueOnce({ active: true, value: 1 })
      .mockRejectedValue(new Error('offline'))
    const { result } = renderHook(() => useReliablePolling({
      key: 'run-2',
      intervalMs: 100,
      fetcher: () => fetcher(),
      shouldPoll: (value) => value.active,
      describeError: (error) => (error as Error).message,
    }))

    await act(async () => Promise.resolve())
    for (const delay of [100, 100, 200, 400]) {
      await act(async () => vi.advanceTimersByTimeAsync(delay))
    }
    expect(result.current.data).toEqual({ active: true, value: 1 })
    expect(result.current.failureCount).toBe(4)
    expect(result.current.paused).toBe(true)

    fetcher.mockResolvedValueOnce({ active: false, value: 2 })
    await act(async () => {
      result.current.retry()
      await Promise.resolve()
    })
    expect(result.current.data).toEqual({ active: false, value: 2 })
    expect(result.current.paused).toBe(false)
    expect(result.current.error).toBeNull()
  })
})
