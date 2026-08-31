import { useEffect, useRef, useState } from 'react'
import type { PointerEvent as ReactPointerEvent, ReactNode } from 'react'
import {
  clampWidth,
  computeColumns,
  SIDEBAR_AUTO_COLLAPSE,
  SIDEBAR_DEFAULT,
  SIDEBAR_MAX,
  SIDEBAR_MIN,
} from './columns'
import type { PanelState } from './panels'
import './shell.css'

/**
 * 一个拖拽手柄：指针捕获 + 用 rAF 节流地上报相对拖拽起点的位移。
 *
 * 位移是相对**起点**而不是上一帧，所以中途丢帧不会让宽度累积漂移。
 * 起点在 pointerdown 时由父组件冻结（见 AppFrame 的 base），整个手势期间不变。
 */
function DragHandle({
  side,
  left,
  onStart,
  onDrag,
  onEnd,
}: {
  side: 'sidebar' | 'details'
  left: number
  onStart: () => void
  onDrag: (dx: number) => void
  onEnd: () => void
}) {
  const [dragging, setDragging] = useState(false)
  const origin = useRef(0)
  const latest = useRef(0)
  const frame = useRef<number | null>(null)

  function onPointerDown(event: ReactPointerEvent<HTMLDivElement>): void {
    event.preventDefault()
    event.currentTarget.setPointerCapture(event.pointerId)
    origin.current = event.clientX
    latest.current = event.clientX
    onStart()
    setDragging(true)
  }

  function onPointerMove(event: ReactPointerEvent<HTMLDivElement>): void {
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) return
    latest.current = event.clientX
    frame.current ??= requestAnimationFrame(() => {
      frame.current = null
      onDrag(latest.current - origin.current)
    })
  }

  function onPointerUp(event: ReactPointerEvent<HTMLDivElement>): void {
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) return
    event.currentTarget.releasePointerCapture(event.pointerId)
    if (frame.current !== null) {
      cancelAnimationFrame(frame.current)
      frame.current = null
    }
    onDrag(latest.current - origin.current)
    setDragging(false)
    onEnd()
  }

  return (
    <div
      className="dsh-handle"
      style={{ left }}
      data-side={side}
      data-dragging={dragging || undefined}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
    />
  )
}

export type AppFrameProps = {
  panels: PanelState
  /** 用更新函数提交，避免把「当前面板状态」再镜像一份到 ref 里。 */
  onPanelsChange: (update: (current: PanelState) => PanelState) => void
  /** 详情栏有内容可展示；没有时框架把它按 0 宽处理。 */
  detailsAvailable: boolean
  /**
   * 侧栏在解出来的宽度上渲染。`expandedWidth` 是「如果它是展开的会有多宽」：
   * 收起动画期间内容要冻结在这个宽度上原地淡出（由滑动的列裁剪），
   * 而这时 `width` 已经是导轨宽度了。
   */
  sidebar: (params: {
    collapsed: boolean
    width: number
    expandedWidth: number
  }) => ReactNode
  center: ReactNode
  details: ReactNode
}

/** 首帧还没量到宽度时先按这个宽度解，避免闪一下导轨形态。 */
const assumedViewport = 1280

/**
 * 三栏外壳：栅格轨道、拖拽手柄、让位链，以及窄视口下的自动收起。
 *
 * 「收起」这件事在这里判定，求解器因此保持无断点：窄视口下手动展开会把偏好
 * （或默认宽度）传下去，由中栏吸收挤压。
 */
export function AppFrame({
  panels,
  onPanelsChange,
  detailsAvailable,
  sidebar,
  center,
  details,
}: AppFrameProps) {
  const frameRef = useRef<HTMLDivElement | null>(null)
  const [viewport, setViewport] = useState(0)

  // 量的是框架自身的盒子而不是窗口：收起侧栏会加宽这一列而窗口没变。
  // ResizeObserver 用 rAF 节流，避免拖拽时每帧多跑一次布局；
  // 环境里没有它（jsdom）就退回 window resize，测量语义不变、只是粒度粗一档。
  useEffect(() => {
    const element = frameRef.current
    if (element === null) return
    const measure = (): void => {
      const width = element.getBoundingClientRect().width
      if (width > 0) setViewport(width)
    }
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', measure)
      return () => window.removeEventListener('resize', measure)
    }
    let raf: number | null = null
    const observer = new ResizeObserver(() => {
      raf ??= requestAnimationFrame(() => {
        raf = null
        measure()
      })
    })
    observer.observe(element)
    return () => {
      observer.disconnect()
      if (raf !== null) cancelAnimationFrame(raf)
    }
  }, [])

  const narrow = viewport > 0 && viewport < SIDEBAR_AUTO_COLLAPSE
  const sidebarCollapsed = narrow ? !panels.narrowExpanded : panels.sidebar === 0
  const sidebarPreference = sidebarCollapsed
    ? 0
    : panels.sidebar === 0
      ? SIDEBAR_DEFAULT
      : panels.sidebar
  const cols = computeColumns(
    viewport || assumedViewport,
    sidebarPreference,
    detailsAvailable ? panels.details : 0,
  )

  // 拖拽基线是「拖拽开始那一刻的渲染宽度」：抓住一根被让位夹住的栏时不能跳回
  // 存下的偏好。整个手势期间冻结，位移因此不会叠加。
  const base = useRef(0)
  const [dragging, setDragging] = useState(false)

  return (
    <div
      ref={frameRef}
      className="dsh-frame"
      style={{
        gridTemplateColumns: `${cols.sidebar}px minmax(0, 1fr) ${cols.details}px`,
      }}
      data-sidebar-collapsed={sidebarCollapsed || undefined}
      data-details-collapsed={cols.details === 0 || undefined}
      data-dragging={dragging || undefined}
    >
      <div className="dsh-frame__sidebar-col">
        {sidebar({
          collapsed: sidebarCollapsed,
          width: cols.sidebar,
          expandedWidth: clampWidth(
            panels.sidebar === 0 ? SIDEBAR_DEFAULT : panels.sidebar,
            SIDEBAR_MIN,
            SIDEBAR_MAX,
          ),
        })}
      </div>
      <div className="dsh-frame__center-col">{center}</div>
      {/* 详情子树在 0 宽时保持挂载：关闭再打开不该丢掉它的滚动位置与展开态。 */}
      <div className="dsh-frame__details-col">{details}</div>
      {/* 收起的导轨是固定宽度，关闭状态下不给缩放手柄。 */}
      {!sidebarCollapsed && (
        <DragHandle
          side="sidebar"
          left={cols.sidebar}
          onStart={() => {
            base.current = cols.sidebar
            setDragging(true)
          }}
          onDrag={(dx) =>
            onPanelsChange((current) => ({
              ...current,
              sidebar: base.current + dx,
            }))
          }
          onEnd={() => setDragging(false)}
        />
      )}
      {cols.details > 0 && (
        <DragHandle
          side="details"
          left={(viewport || assumedViewport) - cols.details}
          onStart={() => {
            base.current = cols.details
            setDragging(true)
          }}
          onDrag={(dx) =>
            onPanelsChange((current) => ({
              ...current,
              details: base.current - dx,
            }))
          }
          onEnd={() => setDragging(false)}
        />
      )}
    </div>
  )
}
