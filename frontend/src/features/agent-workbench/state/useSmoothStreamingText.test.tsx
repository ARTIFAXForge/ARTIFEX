import { renderHook, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { useSmoothStreamingText } from './useSmoothStreamingText'

describe('useSmoothStreamingText', () => {
  it('reveals nothing while there is no target', () => {
    const { result } = renderHook(() => useSmoothStreamingText(null))
    expect(result.current).toBeNull()
  })

  it('reveals the target progressively and catches up', async () => {
    const { result, rerender } = renderHook(
      ({ text }: { text: string | null }) => useSmoothStreamingText(text),
      { initialProps: { text: null as string | null } },
    )
    const target = '流式回答的内容正在生成。'.repeat(5)
    rerender({ text: target })

    // 未追平之前只显示目标的一段前缀，而不是整段砸出来
    expect(result.current).not.toBeNull()
    expect(result.current!.length).toBeLessThan(target.length)
    expect(target.startsWith(result.current!)).toBe(true)

    await waitFor(() => expect(result.current).toBe(target), { timeout: 3_000 })
  })

  it('keeps the revealed prefix when the target appends', async () => {
    const { result, rerender } = renderHook(
      ({ text }: { text: string | null }) => useSmoothStreamingText(text),
      { initialProps: { text: null as string | null } },
    )
    const first = '第一段已经显示完。'
    rerender({ text: first })
    await waitFor(() => expect(result.current).toBe(first), { timeout: 3_000 })

    const second = `${first}新到达的后续内容。`
    rerender({ text: second })
    // 追加不重启：已揭示的前缀保持不动，新内容继续追
    expect(result.current).toBe(first)
    await waitFor(() => expect(result.current).toBe(second), { timeout: 3_000 })
  })

  it('restarts from zero when the target is replaced', async () => {
    const { result, rerender } = renderHook(
      ({ text }: { text: string | null }) => useSmoothStreamingText(text),
      { initialProps: { text: null as string | null } },
    )
    const stale = '重试前的作废文本。'
    rerender({ text: stale })
    await waitFor(() => expect(result.current).toBe(stale), { timeout: 3_000 })

    const retried = '重试之后的有效回答。'
    rerender({ text: retried })
    // 替换即重启：作废文本立刻消失，不与新文本拼接
    expect(result.current).toBe('')
    await waitFor(() => expect(result.current).toBe(retried), { timeout: 3_000 })
  })

  it('resets when the target is cleared', async () => {
    const { result, rerender } = renderHook(
      ({ text }: { text: string | null }) => useSmoothStreamingText(text),
      { initialProps: { text: null as string | null } },
    )
    rerender({ text: '一段文本' })
    await waitFor(() => expect(result.current).toBe('一段文本'), { timeout: 3_000 })

    rerender({ text: null })
    expect(result.current).toBeNull()
  })
})
