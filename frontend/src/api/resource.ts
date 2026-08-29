/**
 * 查询层的 React 门面。内核在 `resourceClient.ts`（不含 React，可直接用
 * node:test 跑）；这里只负责订阅与生命周期。
 *
 * 签名刻意向 TanStack Query 靠拢：`useResource(key, fetcher, { staleTime })`
 * 对应 `useQuery`，`useMutation({ mutationFn })` 对应 `useMutation`，
 * `resourceClient.setQueryData` 对应 `queryClient.setQueryData`。
 * 将来能装依赖时，替换掉本文件即可，调用点不必大改。
 */

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react'
import {
  ResourceClient,
  resourceClient,
  serializeResourceKey,
  type ResourceFetcher,
  type ResourceKey,
  type ResourceOptions,
  type ResourceState,
  type ResourceStatus,
} from './resourceClient.ts'

export {
  ResourceClient,
  resourceClient,
  serializeResourceKey,
  type ResourceFetcher,
  type ResourceKey,
  type ResourceOptions,
  type ResourceState,
  type ResourceStatus,
}

export type UseResourceOptions = ResourceOptions & {
  /** 条件查询：为 false 时不发请求，也不会占用缓存条目。 */
  enabled?: boolean
  client?: ResourceClient
}

export type UseResourceResult<T> = ResourceState<T> & {
  refetch: () => Promise<T | undefined>
}

export function useResource<T>(
  key: ResourceKey,
  fetcher: ResourceFetcher<T>,
  options: UseResourceOptions = {},
): UseResourceResult<T> {
  const { enabled = true, client = resourceClient, ...resourceOptions } = options
  const keyHash = client.resolveKey(key)

  // fetcher 通常是行内箭头函数，每次渲染都是新引用；放进 ref 才不会让
  // 下面的 effect 每渲染一次就重新取一次数。同步必须发生在 effect 里（渲染期间
  // 写 ref 会被 react-hooks/refs 拦下），而且要排在取数 effect 之前 —— effect
  // 按声明顺序执行，这样取数拿到的永远是本次渲染的 fetcher。
  const fetcherRef = useRef(fetcher)
  useEffect(() => {
    fetcherRef.current = fetcher
  })

  const subscribe = useCallback(
    (listener: () => void) => client.subscribe(key, listener),
    // key 的身份由 keyHash 决定，直接依赖 key 数组会因为字面量每次新建而抖动。
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [client, keyHash],
  )

  const getSnapshot = useCallback(
    () => client.getState<T>(key),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [client, keyHash],
  )

  const state = useSyncExternalStore(subscribe, getSnapshot, getSnapshot)

  useEffect(() => {
    if (!enabled) return
    void client
      .ensure(key, (context) => fetcherRef.current(context), resourceOptions)
      .catch(() => {
        // 状态已经写进缓存条目，这里只是防止未处理的 rejection。
      })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, keyHash, enabled])

  const refetch = useCallback(async () => {
    try {
      return await client.fetch(
        key,
        (context) => fetcherRef.current(context),
        resourceOptions,
      )
    } catch {
      return undefined
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, keyHash])

  return { ...state, refetch }
}

export type UseMutationOptions<TInput, TOutput> = {
  mutationFn: (input: TInput) => Promise<TOutput>
  onSuccess?: (output: TOutput, input: TInput) => void
  onError?: (error: unknown, input: TInput) => void
}

export type UseMutationResult<TInput, TOutput> = {
  mutate: (input: TInput) => Promise<TOutput>
  status: ResourceStatus
  data: TOutput | undefined
  error: unknown
  isPending: boolean
  reset: () => void
}

export function useMutation<TInput, TOutput>(
  options: UseMutationOptions<TInput, TOutput>,
): UseMutationResult<TInput, TOutput> {
  const optionsRef = useRef(options)
  useEffect(() => {
    optionsRef.current = options
  })

  const [state, setState] = useState<{
    status: ResourceStatus
    data: TOutput | undefined
    error: unknown
  }>({ status: 'idle', data: undefined, error: undefined })

  const mountedRef = useRef(true)
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  const mutate = useCallback(async (input: TInput) => {
    setState({ status: 'pending', data: undefined, error: undefined })
    try {
      const data = await optionsRef.current.mutationFn(input)
      if (mountedRef.current) {
        setState({ status: 'success', data, error: undefined })
      }
      optionsRef.current.onSuccess?.(data, input)
      return data
    } catch (error) {
      if (mountedRef.current) {
        setState({ status: 'error', data: undefined, error })
      }
      optionsRef.current.onError?.(error, input)
      throw error
    }
  }, [])

  const reset = useCallback(() => {
    setState({ status: 'idle', data: undefined, error: undefined })
  }, [])

  return {
    mutate,
    status: state.status,
    data: state.data,
    error: state.error,
    isPending: state.status === 'pending',
    reset,
  }
}
