import { useCallback, useEffect, useState } from 'react'
import { ApiRequestError } from '../../api/client.ts'

export type PanelStatus = 'loading' | 'ready' | 'error'

export type PanelResource<T> = {
  status: PanelStatus
  data: T | null
  error: string | null
  reload: () => void
}

type PanelSnapshot<T> = {
  /** 产出这份结果的那一轮请求的输入，用来判断结果是否还对得上当前参数。 */
  load: (signal: AbortSignal) => Promise<T>
  resetKey: number
  retryKey: number
  data: T | null
  error: string | null
}

export function describeApiError(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return error.message
  }
  if (error instanceof Error) return error.message
  return '面板加载失败'
}

/**
 * 每个面板一份独立的请求状态：一个接口失败不影响其他面板，筛选变化或卸载时
 * 通过 AbortController 取消上一轮请求。`load` 由调用方用 `useCallback` 固定，
 * `resetKey` 用来响应页面级刷新。
 *
 * 加载态是推导出来的而不是在 effect 里写回去的——只要已有结果对应的输入和当前
 * 输入不一致，这个面板就还在加载，因此筛选一变旧数据立即失效，也不会多出一轮
 * 级联渲染。
 *
 * 代价是 `load` 的引用身份就是缓存键：调用方必须用 `useCallback` 把它稳住，
 * 传一个每次渲染都新建的内联函数会让这个面板永远停在 loading。
 */
export function usePanel<T>(
  load: (signal: AbortSignal) => Promise<T>,
  resetKey: number,
): PanelResource<T> {
  const [snapshot, setSnapshot] = useState<PanelSnapshot<T> | null>(null)
  const [retryKey, setRetryKey] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    let cancelled = false

    load(controller.signal).then(
      (data) => {
        if (cancelled) return
        setSnapshot({ load, resetKey, retryKey, data, error: null })
      },
      (error: unknown) => {
        // 主动取消不是失败，不能把它渲染成错误态。
        if (cancelled || controller.signal.aborted) return
        setSnapshot({
          load,
          resetKey,
          retryKey,
          data: null,
          error: describeApiError(error),
        })
      },
    )

    return () => {
      cancelled = true
      controller.abort()
    }
  }, [load, resetKey, retryKey])

  const current =
    snapshot &&
    snapshot.load === load &&
    snapshot.resetKey === resetKey &&
    snapshot.retryKey === retryKey
      ? snapshot
      : null

  const reload = useCallback(() => {
    setRetryKey((key) => key + 1)
  }, [])

  return {
    status:
      current === null ? 'loading' : current.error === null ? 'ready' : 'error',
    data: current?.data ?? null,
    error: current?.error ?? null,
    reload,
  }
}
