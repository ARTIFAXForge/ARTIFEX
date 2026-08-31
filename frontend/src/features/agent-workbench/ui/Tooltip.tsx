import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { FocusEvent, MouseEvent, ReactNode } from 'react'
import './primitives.css'

/** 气泡相对锚点的位置。 */
export type TooltipSide = 'right' | 'bottom' | 'top'

type Anchored = { x: number; top: number; bottom: number }

const edgeMargin = 12

/**
 * 悬停 / 聚焦提示气泡。
 *
 * 锚点包在一个 `display: contents` 的 span 里：这个盒子在布局上不存在，
 * flex/grid 仍然把里面的控件当直接子项排，所以包一层不会像普通 wrapper 那样
 * 改变锚点的布局上下文；同时事件处理器挂在真实 DOM 元素上，几何直接从
 * `currentTarget` 上量——组件因此不需要持有元素引用，也不用做 ref 转发
 * （包一个 Tooltip 不会悄悄切断调用方自己的 ref）。
 *
 * 气泡用 fixed 定位，不需要 portal 也能逃出祖先的 overflow 裁剪。
 *
 * 悬停与聚焦是两个独立触发源，必须都松开气泡才消失——否则「鼠标划开一个仍处于
 * 键盘焦点的按钮」会把提示吞掉。悬停有延迟，键盘聚焦立即显示。
 */
export function Tooltip({
  label,
  side = 'right',
  delayMs = 0,
  disabled = false,
  dismissOnClick = false,
  children,
}: {
  label: string
  side?: TooltipSide
  delayMs?: number
  disabled?: boolean
  /** Hide an already visible hint after activating its control. */
  dismissOnClick?: boolean
  children: ReactNode
}) {
  // 记锚点的上下边而不是最终坐标：垂直翻转要从对侧边重新推导气泡的 top。
  // hover / focus 一起存进同一份状态，这样「两个触发源都松开才消失」是一次
  // 原子更新，不需要额外的 ref 去记谁还按着。
  const [state, setState] = useState<{
    pos: Anchored
    hover: boolean
    focus: boolean
  } | null>(null)
  const [placement, setPlacement] = useState<TooltipSide>(side)
  const bubble = useRef<HTMLSpanElement | null>(null)
  const showTimer = useRef<number | null>(null)

  // disabled 期间**不渲染**气泡，而不是在 effect 里把状态清掉——后者是同步的
  // setState，会引出一次级联渲染。
  const pos = state?.pos ?? null
  const visible = !disabled && pos !== null

  const y =
    pos === null
      ? 0
      : placement === 'right'
        ? pos.top + (pos.bottom - pos.top) / 2
        : placement === 'top'
          ? pos.top - 8
          : pos.bottom + 8

  // 视口贴边处理：fixed 定位不知道边界，居中的气泡贴着右边缘会被裁掉，页面
  // 底部锚点的下方气泡会跑出屏幕。水平方向往回滑，垂直方向翻到对侧——翻转是
  // 唯一不会盖住正在被阅读的锚点的处理方式。每次测量先复位，短标签或窗口变大
  // 时上一次的修正会自然释放。
  useLayoutEffect(() => {
    if (!visible || pos === null) return
    const fit = (): void => {
      const element = bubble.current
      if (element === null) return
      element.style.left = `${pos.x}px`
      const rect = element.getBoundingClientRect()
      let dx = 0
      if (rect.right > window.innerWidth - edgeMargin) {
        dx = window.innerWidth - edgeMargin - rect.right
      }
      if (rect.left + dx < edgeMargin) dx = edgeMargin - rect.left
      element.style.left = `${pos.x + dx}px`
      if (side === 'right') return
      // 只翻到真的放得下的一侧，两侧都放不下就保持原位，避免来回抖。
      const fitsBelow =
        pos.bottom + 8 + rect.height <= window.innerHeight - edgeMargin
      const fitsAbove = pos.top - 8 - rect.height >= edgeMargin
      if (placement === 'bottom' && !fitsBelow && fitsAbove) setPlacement('top')
      if (placement === 'top' && !fitsAbove && fitsBelow) setPlacement('bottom')
    }
    fit()
    window.addEventListener('resize', fit)
    return () => window.removeEventListener('resize', fit)
  }, [placement, pos, side, visible, label])

  // 卸载时收掉待触发的延迟显示。
  useEffect(
    () => () => {
      if (showTimer.current !== null) window.clearTimeout(showTimer.current)
    },
    [],
  )

  function cancelShow(): void {
    if (showTimer.current === null) return
    window.clearTimeout(showTimer.current)
    showTimer.current = null
  }

  /**
   * 量的是被包住的那个控件，不是包装 span：`display: contents` 的元素不生成
   * 盒子，对它取 getBoundingClientRect 会得到一个空矩形。
   */
  function anchorOf(wrapper: HTMLElement): Anchored {
    const element = wrapper.firstElementChild ?? wrapper
    const rect = element.getBoundingClientRect()
    return {
      x: side === 'right' ? rect.right + 10 : rect.left + rect.width / 2,
      top: rect.top,
      bottom: rect.bottom,
    }
  }

  function onMouseEnter(event: MouseEvent<HTMLSpanElement>): void {
    if (disabled) return
    const element = event.currentTarget
    cancelShow()
    const reveal = (): void => {
      setPlacement(side)
      setState((current) => ({
        pos: anchorOf(element),
        hover: true,
        focus: current?.focus ?? false,
      }))
    }
    if (delayMs <= 0) {
      reveal()
      return
    }
    showTimer.current = window.setTimeout(() => {
      showTimer.current = null
      // 元素在延迟期间被卸载（切换会话、收起侧栏）就不必再显示了。
      if (element.isConnected) reveal()
    }, delayMs)
  }

  function onMouseLeave(): void {
    cancelShow()
    setState((current) =>
      current !== null && current.focus ? { ...current, hover: false } : null,
    )
  }

  function onFocus(event: FocusEvent<HTMLSpanElement>): void {
    if (disabled) return
    const element = event.currentTarget
    cancelShow()
    setPlacement(side)
    setState((current) => ({
      pos: anchorOf(element),
      hover: current?.hover ?? false,
      focus: true,
    }))
  }

  function onBlur(): void {
    cancelShow()
    setState((current) =>
      current !== null && current.hover ? { ...current, focus: false } : null,
    )
  }

  function dismiss(): void {
    cancelShow()
    setState(null)
  }

  return (
    <>
      <span
        style={{ display: 'contents' }}
        onMouseEnter={onMouseEnter}
        onMouseLeave={onMouseLeave}
        onFocus={onFocus}
        onBlur={onBlur}
        onClickCapture={dismissOnClick ? dismiss : undefined}
      >
        {children}
      </span>
      {visible && label && (
        <span
          ref={bubble}
          className="dsh-tip"
          data-side={placement}
          style={{ left: pos.x, top: y }}
          role="tooltip"
        >
          {label}
        </span>
      )}
    </>
  )
}
