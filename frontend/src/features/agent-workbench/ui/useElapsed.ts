import { useEffect, useState } from 'react'

/**
 * 每秒走一次的秒表，只在 `live` 为真时计时；停下后不再重渲染。
 *
 * @returns 自 `startedAt` 起的毫秒数；`startedAt` 缺失或不可解析时为 null。
 */
export function useElapsed(
  startedAt: string | null,
  live: boolean,
): number | null {
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    if (!live) return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [live])

  if (!startedAt) return null
  const started = Date.parse(startedAt)
  if (!Number.isFinite(started)) return null
  return Math.max(0, now - started)
}
