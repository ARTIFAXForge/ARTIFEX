import { useEffect, useState } from 'react'

/** 基础揭示速度：再慢也别低于这个字/秒，否则读起来像卡顿。 */
const minRevealRate = 40
/** 追赶视界：积压越多揭示越快，最多在这个秒数内追平到达的文本。 */
const catchUpHorizonSeconds = 1.5
const tickMs = 50

/**
 * 把按段到达的流式增量摊成连续的打字机效果。
 *
 * 事件流每次送达的是几百毫秒的一小段文本，直接渲染就会「一次蹦一块」。
 * 到达的文本只是目标，画面按固定节奏向目标推进：积压少时按基础速度匀速
 * 出字，积压多时按追赶视界加速，保证永远追得上。目标被替换（provider
 * 重试，index 0 重启）或清空时，游标归零重新开始。
 *
 * 刻意只让定时器回调写 state（react-hooks/set-state-in-effect 会拦下在
 * effect 里同步 setState 的写法），渲染期对 state 做纯派生：目标一变，
 * 不是它的前缀延续就立刻按零处理，绝不把旧游标拼进新文本。
 */
export function useSmoothStreamingText(target: string | null): string | null {
  const [state, setState] = useState({ target: '', revealed: 0 })

  useEffect(() => {
    if (target === null) return
    const timer = window.setInterval(() => {
      setState((current) => {
        const continues =
          current.target !== '' && target.startsWith(current.target)
        const base = continues ? current.revealed : 0
        if (base >= target.length && current.target === target) return current
        if (base >= target.length) return { target, revealed: base }
        const remaining = target.length - base
        const rate = Math.max(minRevealRate, remaining / catchUpHorizonSeconds)
        return {
          target,
          revealed: Math.min(
            target.length,
            base + Math.max(1, Math.round(rate * (tickMs / 1000))),
          ),
        }
      })
    }, tickMs)
    return () => window.clearInterval(timer)
  }, [target])

  if (target === null) return null
  const continues = state.target !== '' && target.startsWith(state.target)
  const revealed = continues ? Math.min(state.revealed, target.length) : 0
  return target.slice(0, revealed)
}
