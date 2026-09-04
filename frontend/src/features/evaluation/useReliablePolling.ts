import { useCallback, useEffect, useRef, useState } from 'react'

const pollingMaxDelayMs = 30_000
const pollingFailureLimit = 4

type PollingState<T> = {
  key: string | null
  data: T | null
  error: string | null
  failureCount: number
  paused: boolean
}

type ReliablePollingOptions<T> = {
  key: string | null
  enabled?: boolean
  refreshToken?: number
  intervalMs: number
  fetcher: (signal: AbortSignal) => Promise<T>
  shouldPoll: (data: T) => boolean
  describeError: (error: unknown) => string
}

export type ReliablePollingResult<T> = Omit<PollingState<T>, 'key'> & {
  retry: () => void
}

function retryDelay(intervalMs: number, failureCount: number): number {
  return Math.min(intervalMs * 2 ** Math.max(0, failureCount - 1), pollingMaxDelayMs)
}

/** A small, key-safe polling loop for long-running evaluation resources. */
export function useReliablePolling<T>({
  key,
  enabled = true,
  refreshToken = 0,
  intervalMs,
  fetcher,
  shouldPoll,
  describeError,
}: ReliablePollingOptions<T>): ReliablePollingResult<T> {
  const [retryToken, setRetryToken] = useState(0)
  const [state, setState] = useState<PollingState<T>>({
    key: null,
    data: null,
    error: null,
    failureCount: 0,
    paused: false,
  })
  const dataRef = useRef<{ key: string; data: T } | null>(null)
  const fetcherRef = useRef(fetcher)
  const shouldPollRef = useRef(shouldPoll)
  const describeErrorRef = useRef(describeError)

  useEffect(() => {
    fetcherRef.current = fetcher
    shouldPollRef.current = shouldPoll
    describeErrorRef.current = describeError
  })

  useEffect(() => {
    if (!enabled || key === null) return

    const resourceKey = key
    const controller = new AbortController()
    let cancelled = false
    let timer: number | undefined
    let failureCount = 0
    let lastData = dataRef.current?.key === resourceKey ? dataRef.current.data : null

    function schedule(delay: number) {
      timer = window.setTimeout(() => void load(), delay)
    }

    async function load() {
      try {
        const data = await fetcherRef.current(controller.signal)
        if (cancelled) return
        lastData = data
        failureCount = 0
        dataRef.current = { key: resourceKey, data }
        setState({ key: resourceKey, data, error: null, failureCount: 0, paused: false })
        if (shouldPollRef.current(data)) schedule(intervalMs)
      } catch (error: unknown) {
        if (cancelled || controller.signal.aborted) return
        failureCount += 1
        const paused = failureCount >= pollingFailureLimit
        setState((current) => ({
          key: resourceKey,
          data: current.key === resourceKey ? current.data : lastData,
          error: describeErrorRef.current(error),
          failureCount,
          paused,
        }))
        if (!paused && (lastData === null || shouldPollRef.current(lastData))) {
          schedule(retryDelay(intervalMs, failureCount))
        }
      }
    }

    void load()
    return () => {
      cancelled = true
      controller.abort()
      if (timer !== undefined) window.clearTimeout(timer)
    }
  }, [enabled, intervalMs, key, refreshToken, retryToken])

  const retry = useCallback(() => setRetryToken((value) => value + 1), [])
  if (!enabled || key === null || state.key !== key) {
    return { data: null, error: null, failureCount: 0, paused: false, retry }
  }
  return { data: state.data, error: state.error, failureCount: state.failureCount, paused: state.paused, retry }
}
