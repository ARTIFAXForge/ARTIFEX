/**
 * 自研的最小查询层内核（不依赖 React，便于用 node:test 直接跑）。
 *
 * 为什么自研：本环境装不了 TanStack Query，而现状是每个 feature 各自 `useEffect`
 * + `AbortController`，既没有去重也没有缓存 —— 一次图谱下钻会把同一批请求发三遍，
 * 「创建快照 → 跳路由」会连拉两次同一份 export。接口签名刻意向 TanStack 靠拢
 * （`queryKey` / `staleTime` / `gcTime` / `setQueryData` / `mutate`），
 * 将来能装依赖时可以基本无痛切换。
 *
 * 五个原语：in-flight 去重、内存缓存 + staleTime/gcTime、AbortController 生命周期、
 * 退避重试、订阅通知（供 useSyncExternalStore 消费）。
 */

import { isAbortError, isRetryableApiError } from '../shared/errors/apiError.ts'
import { getApiRequestContext } from './client.ts'

export type ResourceKeyPart = string | number | boolean | null | undefined
export type ResourceKey = readonly ResourceKeyPart[]

export type ResourceStatus = 'idle' | 'pending' | 'success' | 'error'

export type ResourceState<T> = {
  status: ResourceStatus
  data: T | undefined
  error: unknown
  isFetching: boolean
  /** 数据写入缓存的时刻（客户端时钟），staleTime 以此为基准。 */
  updatedAt: number | null
}

export type ResourceFetcher<T> = (context: {
  signal: AbortSignal
}) => Promise<T>

export type ResourceOptions = {
  /** 多久之内认为缓存新鲜、不再发请求。默认 30s。 */
  staleTime?: number
  /** 最后一个订阅者离开后，缓存条目还保留多久。默认 5min。 */
  gcTime?: number
  /** 最多重试几次（只对网络错误与 5xx 生效）。默认 2。 */
  retry?: number
}

export type ResourceClientOptions = {
  now?: () => number
  wait?: (ms: number) => Promise<void>
  /** key 的工作区前缀来源。切工作区自动隔离缓存。 */
  getWorkspaceId?: () => string | null | undefined
  retryDelay?: (attempt: number) => number
}

const defaultStaleTime = 30_000
const defaultGcTime = 300_000
const defaultRetry = 2

const idleState: ResourceState<never> = {
  status: 'idle',
  data: undefined,
  error: undefined,
  isFetching: false,
  updatedAt: null,
}

type Entry = {
  state: ResourceState<unknown>
  listeners: Set<() => void>
  promise: Promise<unknown> | null
  controller: AbortController | null
  gcTimer: ReturnType<typeof setTimeout> | null
  gcTime: number
}

export function serializeResourceKey(
  key: ResourceKey,
  workspaceId: string | null | undefined,
): string {
  // 工作区前缀必须在最外层：同一个 key 在两个工作区下是两份完全不同的数据，
  // 共用一个条目会让切工作区后短暂看到上一个工作区的内容。
  return `ws:${workspaceId ?? '-'}|${JSON.stringify(key)}`
}

export class ResourceClient {
  private readonly entries = new Map<string, Entry>()
  private readonly now: () => number
  private readonly wait: (ms: number) => Promise<void>
  private readonly getWorkspaceId: () => string | null | undefined
  private readonly retryDelay: (attempt: number) => number

  constructor(options: ResourceClientOptions = {}) {
    this.now = options.now ?? (() => Date.now())
    this.wait =
      options.wait ??
      ((ms) => new Promise<void>((resolve) => setTimeout(resolve, ms)))
    this.getWorkspaceId = options.getWorkspaceId ?? (() => null)
    this.retryDelay = options.retryDelay ?? ((attempt) => 300 * 2 ** attempt)
  }

  resolveKey(key: ResourceKey): string {
    return serializeResourceKey(key, this.getWorkspaceId())
  }

  getState<T>(key: ResourceKey): ResourceState<T> {
    const entry = this.entries.get(this.resolveKey(key))
    return (entry?.state ?? idleState) as ResourceState<T>
  }

  subscribe(key: ResourceKey, listener: () => void): () => void {
    const hash = this.resolveKey(key)
    const entry = this.ensureEntry(hash, defaultGcTime)
    entry.listeners.add(listener)
    if (entry.gcTimer !== null) {
      clearTimeout(entry.gcTimer)
      entry.gcTimer = null
    }

    return () => {
      entry.listeners.delete(listener)
      if (entry.listeners.size > 0) return
      // 订阅者归零 = 没人再关心这次请求的结果，继续跑只是白烧一个连接。
      entry.controller?.abort()
      entry.controller = null
      entry.promise = null
      const gcTimer = setTimeout(() => {
        this.entries.delete(hash)
      }, entry.gcTime)
      // 缓存回收是纯粹的清理，绝不该把宿主留在活着的状态 —— 在 node:test 里
      // 一个 5 分钟的 gc 定时器会把整个测试进程吊住 5 分钟。
      ;(gcTimer as unknown as { unref?: () => void }).unref?.()
      entry.gcTimer = gcTimer
    }
  }

  /** 尊重 staleTime：新鲜就直接返回缓存，不发请求。 */
  ensure<T>(
    key: ResourceKey,
    fetcher: ResourceFetcher<T>,
    options: ResourceOptions = {},
  ): Promise<T> {
    const hash = this.resolveKey(key)
    const entry = this.ensureEntry(hash, options.gcTime ?? defaultGcTime)
    const staleTime = options.staleTime ?? defaultStaleTime

    if (
      entry.state.status === 'success' &&
      entry.state.updatedAt !== null &&
      this.now() - entry.state.updatedAt < staleTime
    ) {
      return Promise.resolve(entry.state.data as T)
    }

    return this.fetch(key, fetcher, options)
  }

  /** 无视 staleTime 强制取数，但仍然参与 in-flight 去重。 */
  fetch<T>(
    key: ResourceKey,
    fetcher: ResourceFetcher<T>,
    options: ResourceOptions = {},
  ): Promise<T> {
    const hash = this.resolveKey(key)
    const entry = this.ensureEntry(hash, options.gcTime ?? defaultGcTime)

    // 去重：并发的同 key 请求复用同一个 Promise，而不是各发一次。
    if (entry.promise) return entry.promise as Promise<T>

    const controller = new AbortController()
    entry.controller = controller
    this.setState(hash, {
      ...entry.state,
      status: entry.state.status === 'success' ? 'success' : 'pending',
      isFetching: true,
    })

    const promise = this.runWithRetry(
      fetcher,
      controller.signal,
      options.retry ?? defaultRetry,
    )
      .then((data) => {
        if (entry.promise === promise) {
          entry.promise = null
          entry.controller = null
          this.setState(hash, {
            status: 'success',
            data,
            error: undefined,
            isFetching: false,
            updatedAt: this.now(),
          })
        }
        return data
      })
      .catch((error: unknown) => {
        if (entry.promise === promise) {
          entry.promise = null
          entry.controller = null
          const current = this.entries.get(hash)?.state ?? idleState
          // 中止不是失败：把状态留在原地，否则每次切 key 都会闪一屏错误。
          this.setState(
            hash,
            isAbortError(error)
              ? { ...current, isFetching: false }
              : { ...current, status: 'error', error, isFetching: false },
          )
        }
        throw error
      })

    entry.promise = promise
    return promise
  }

  /**
   * 预填缓存。创建快照后拿到的就是 export 本体，写进来可以让紧接着的路由跳转
   * 直接命中缓存，消除第二次拉取。
   */
  setQueryData<T>(key: ResourceKey, data: T): void {
    const hash = this.resolveKey(key)
    this.ensureEntry(hash, defaultGcTime)
    this.setState(hash, {
      status: 'success',
      data,
      error: undefined,
      isFetching: false,
      updatedAt: this.now(),
    })
  }

  /** 让条目立刻变陈旧，下一次 ensure 必然重新取数。 */
  invalidate(key: ResourceKey): void {
    const hash = this.resolveKey(key)
    const entry = this.entries.get(hash)
    if (!entry) return
    this.setState(hash, { ...entry.state, updatedAt: null })
  }

  clear(): void {
    for (const entry of this.entries.values()) {
      if (entry.gcTimer !== null) clearTimeout(entry.gcTimer)
      entry.controller?.abort()
    }
    this.entries.clear()
  }

  private ensureEntry(hash: string, gcTime: number): Entry {
    const existing = this.entries.get(hash)
    if (existing) return existing
    const entry: Entry = {
      state: idleState,
      listeners: new Set(),
      promise: null,
      controller: null,
      gcTimer: null,
      gcTime,
    }
    this.entries.set(hash, entry)
    return entry
  }

  private setState(hash: string, state: ResourceState<unknown>): void {
    const entry = this.entries.get(hash)
    if (!entry) return
    entry.state = state
    for (const listener of entry.listeners) listener()
  }

  private async runWithRetry<T>(
    fetcher: ResourceFetcher<T>,
    signal: AbortSignal,
    retries: number,
  ): Promise<T> {
    let attempt = 0

    for (;;) {
      try {
        return await fetcher({ signal })
      } catch (error) {
        if (
          attempt >= retries ||
          signal.aborted ||
          !isRetryableApiError(error)
        ) {
          throw error
        }
        await this.wait(this.retryDelay(attempt))
        attempt += 1
      }
    }
  }
}

/** 应用级单例。测试里请自己 `new ResourceClient({...})` 以获得干净的缓存。 */
export const resourceClient = new ResourceClient({
  getWorkspaceId: () => getApiRequestContext().workspaceId,
})
