/**
 * `Retry-After` 的秒数倒计时。
 *
 * 单独成文件有两个原因：`react-refresh` 的 only-export-components 不允许组件文件
 * 同时导出非组件；而「还要等几秒」本身也和「一条错误长什么样」无关。
 *
 * 刻意**不**在 effect 里把 state 同步回 props：那会引发级联渲染（也会被
 * react-hooks 的 set-state-in-effect 拦下）。冷却秒数变了就换一次挂载 ——
 * 调用点给用到本 hook 的组件一个随秒数变化的 `key` 即可。
 */

import { useEffect, useState } from 'react'

/** 传 null / 0 表示没有冷却期，返回值恒为 0。 */
export function useRetryCountdown(seconds: number | null): number {
  const [remaining, setRemaining] = useState(seconds ?? 0)

  useEffect(() => {
    if (!seconds || seconds <= 0) return

    const timer = setInterval(() => {
      setRemaining((current) => (current <= 1 ? 0 : current - 1))
    }, 1_000)

    return () => clearInterval(timer)
  }, [seconds])

  return remaining
}
