import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { PointerEvent as ReactPointerEvent, ReactNode } from 'react'
import { ArrowDown, PanelRight, Pause, Play } from 'lucide-react'
import { cx } from '../ui/cx'
import { Tooltip } from '../ui/Tooltip'
import { useAgentWorkbenchLanguage } from '../i18n'
import './conversation.css'

export type ConversationTab = 'chat' | 'trajectory'

export type ConversationRootProps = {
  title: string
  /** 头部右侧的运行胶囊；null 表示这一刻没有可说的运行状态。 */
  runPill: ReactNode
  activeTab: ConversationTab
  onTabChange: (tab: ConversationTab) => void
  canPause: boolean
  canResume: boolean
  isControlPending: boolean
  onPause: () => void
  onResume: () => void
  detailsOpen: boolean
  onToggleDetails: () => void
  /** hero：空会话的居中形态；active：转录 + 粘底输入。 */
  phase: 'hero' | 'active'
  /** 轨迹这类自带滚动容器的视图，接管整块而不共享转录的滚动流。 */
  fullBleed: boolean
  children: ReactNode
  /** 输入座位：输入卡，或接管它的追问 / 审批卡。 */
  seat: ReactNode
  /** 内容变化时若原本贴底则继续贴底；这个值变了就重新判定一次。 */
  stickToken: string
}

const widthPreferenceKey = 'dsh.conversation.contentWidth'
const contentMin = 640
const contentEdgeBudget = 176

function readWidthPreference(): number | null {
  const raw = localStorage.getItem(widthPreferenceKey)
  if (raw === null) return null
  const value = Number(raw)
  return Number.isFinite(value) && value > 0 ? value : null
}

function resolveContentWidth(columnWidth: number, preference: number | null): number {
  const max = Math.max(contentMin, columnWidth - contentEdgeBudget)
  if (preference !== null) return Math.min(Math.max(preference, contentMin), max)
  return Math.max(680, Math.min(columnWidth * 0.64, 920))
}

function WidthHandle({
  side,
  onStart,
  onDrag,
  onCommit,
  onEnd,
}: {
  side: 'left' | 'right'
  onStart: () => number
  onDrag: (width: number) => void
  onCommit: (width: number) => void
  onEnd: () => void
}) {
  const [dragging, setDragging] = useState(false)
  const base = useRef(0)
  const origin = useRef(0)
  const latest = useRef(0)
  const frame = useRef<number | null>(null)

  const outwardWidth = useCallback(() => {
    const distance = latest.current - origin.current
    return base.current + (side === 'right' ? distance : -distance) * 2
  }, [side])

  const cancelFrame = useCallback(() => {
    if (frame.current === null) return
    cancelAnimationFrame(frame.current)
    frame.current = null
  }, [])

  const pointerDown = useCallback((event: ReactPointerEvent<HTMLDivElement>) => {
    event.preventDefault()
    event.currentTarget.setPointerCapture(event.pointerId)
    origin.current = event.clientX
    latest.current = event.clientX
    base.current = onStart()
    setDragging(true)
  }, [onStart])

  const pointerMove = useCallback((event: ReactPointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect()
    event.currentTarget.style.setProperty(
      '--dsh-width-handle-pointer-y',
      `${event.clientY - box.top}px`,
    )
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) return
    latest.current = event.clientX
    frame.current ??= requestAnimationFrame(() => {
      frame.current = null
      onDrag(outwardWidth())
    })
  }, [onDrag, outwardWidth])

  const pointerUp = useCallback((event: ReactPointerEvent<HTMLDivElement>) => {
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) return
    event.currentTarget.releasePointerCapture(event.pointerId)
    cancelFrame()
    latest.current = event.clientX
    if (latest.current !== origin.current) onCommit(outwardWidth())
    setDragging(false)
    onEnd()
  }, [cancelFrame, onCommit, onEnd, outwardWidth])

  const pointerCancel = useCallback(() => {
    cancelFrame()
    setDragging(false)
    onEnd()
  }, [cancelFrame, onEnd])

  return (
    <div
      className="dsh-conv__width-handle"
      data-side={side}
      data-dragging={dragging || undefined}
      onPointerDown={pointerDown}
      onPointerMove={pointerMove}
      onPointerUp={pointerUp}
      onPointerCancel={pointerCancel}
      onLostPointerCapture={pointerCancel}
    />
  )
}

/**
 * 对话列的外壳：头部 + tab 条 + 滚动体 + 粘底的输入座位。
 *
 * 三件事由这里独占：
 *
 *   1. **共享宽度轴**。列宽用 ResizeObserver 发布成
 *      `--dsh-conversation-column-width`，转录、输入卡、接管卡都从它推导自己的
 *      宽度。用 ResizeObserver 而不是 CSS 容器查询，是因为容器查询会把这棵子树
 *      变成 position:fixed 后代的包含块，浮层与提示气泡会被缩进来。
 *   2. **输入座位的高度**。座位实测高度发布成 `--dsh-composer-height`，
 *      「回到底部」按钮据此让开一个正在长高的草稿框。
 *   3. **贴底**。滚动体是这一列唯一的滚动容器，转录与输入座位在同一条流里，
 *      所以滚轮划过输入卡也能带动整段对话。新内容到达时，只有**原本就贴着底**
 *      的读者会被带到底——正在往回读的人不该被拽走。「回到底部」也归这里：
 *      判定与动作都要用这个滚动容器的几何，放到子组件里只会多一层传递。
 */
export function ConversationRoot({
  title,
  runPill,
  activeTab,
  onTabChange,
  canPause,
  canResume,
  isControlPending,
  onPause,
  onResume,
  detailsOpen,
  onToggleDetails,
  phase,
  fullBleed,
  children,
  seat,
  stickToken,
}: ConversationRootProps) {
  const { text } = useAgentWorkbenchLanguage()
  const root = useRef<HTMLDivElement | null>(null)
  const scroll = useRef<HTMLDivElement | null>(null)
  const seatRef = useRef<HTMLDivElement | null>(null)
  const atBottom = useRef(true)

  const publishWidths = useCallback((element: HTMLDivElement): void => {
    const width = element.getBoundingClientRect().width
    if (width <= 0) return
    element.style.setProperty('--dsh-conversation-column-width', `${width}px`)
    const preference = readWidthPreference()
    if (preference === null) {
      element.style.removeProperty('--dsh-chat-user-width')
    } else {
      element.style.setProperty(
        '--dsh-chat-user-width',
        `${resolveContentWidth(width, preference)}px`,
      )
    }
  }, [])

  // 列宽 → CSS 变量。rAF 节流，拖拽栏宽时不至于每帧多跑一次布局；
  // 环境里没有 ResizeObserver（jsdom）就退回 window resize。
  useEffect(() => {
    const element = root.current
    if (element === null) return
    const publish = (): void => publishWidths(element)
    publish()
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', publish)
      return () => window.removeEventListener('resize', publish)
    }
    let raf: number | null = null
    const observer = new ResizeObserver(() => {
      raf ??= requestAnimationFrame(() => {
        raf = null
        publish()
      })
    })
    observer.observe(element)
    return () => {
      observer.disconnect()
      if (raf !== null) cancelAnimationFrame(raf)
    }
  }, [publishWidths])

  const onHandleStart = useCallback((): number => {
    const element = root.current
    return element === null
      ? 680
      : resolveContentWidth(element.offsetWidth, readWidthPreference())
  }, [])
  const onHandleDrag = useCallback((width: number): void => {
    const element = root.current
    if (element === null) return
    element.style.setProperty(
      '--dsh-chat-user-width',
      `${resolveContentWidth(element.offsetWidth, width)}px`,
    )
  }, [])
  const onHandleCommit = useCallback((width: number): void => {
    const element = root.current
    if (element === null) return
    localStorage.setItem(
      widthPreferenceKey,
      `${resolveContentWidth(element.offsetWidth, width)}`,
    )
  }, [])
  const onHandleEnd = useCallback((): void => {
    if (root.current !== null) publishWidths(root.current)
  }, [publishWidths])

  // 座位高度 → CSS 变量。没有 ResizeObserver 时就不发布：CSS 侧那个变量本来就
  // 带兜底值（152px），少一次订正好过为它再造一套测量。
  useEffect(() => {
    const element = seatRef.current
    const host = root.current
    if (element === null || host === null) return
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => {
      const height = element.getBoundingClientRect().height
      host.style.setProperty('--dsh-composer-height', `${height}px`)
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  const [showToBottom, setShowToBottom] = useState(false)

  const measure = useCallback(() => {
    const element = scroll.current
    if (element === null) return
    const distance =
      element.scrollHeight - element.scrollTop - element.clientHeight
    const bottom = distance <= 24
    atBottom.current = bottom
    setShowToBottom(!bottom && element.scrollHeight > element.clientHeight + 40)
  }, [])

  // 内容变化后，只有原本贴底的读者被带到底。用 layout effect：绘制之前完成，
  // 否则会看到内容先跳一下再被拉回去。
  useLayoutEffect(() => {
    const element = scroll.current
    if (element === null) return
    if (atBottom.current) element.scrollTop = element.scrollHeight
    measure()
  }, [measure, stickToken])

  const scrollToBottom = useCallback(() => {
    const element = scroll.current
    if (element === null) return
    element.scrollTo({ top: element.scrollHeight, behavior: 'smooth' })
  }, [])

  return (
    <div ref={root} className="dsh-conv" data-phase={phase}>
      {phase === 'active' && <div className="dsh-conv__header">
        <div className="dsh-conv__title-row">
          <div className="dsh-conv__crumbs">
            <span className="dsh-conv__crumb" title={title}>
              {title}
            </span>
          </div>
          {runPill}
          <div className="dsh-conv__header-actions">
            {/* 暂停 / 恢复已经有 aria-label。这里不再套 Tooltip：连续切换 Run
                状态时，旧的 focus 与新的 hover 可能同时保留两只气泡，视觉上就会
                变成头部中央那条多余的“暂停 恢复运行”胶囊。 */}
            <button
              type="button"
              className="dsh-conv__icon-btn"
              aria-label={text('暂停运行', 'Pause run')}
              disabled={!canPause || isControlPending}
              onClick={onPause}
            >
              <Pause size={15} strokeWidth={1.8} />
            </button>
            <button
              type="button"
              className="dsh-conv__icon-btn"
              aria-label={text('恢复运行', 'Resume run')}
              disabled={!canResume || isControlPending}
              onClick={onResume}
            >
              <Play size={15} strokeWidth={1.8} />
            </button>
            <Tooltip
              label={detailsOpen ? text('收起运行详情', 'Hide run details') : text('展开运行详情', 'Show run details')}
              side="bottom"
              delayMs={500}
              dismissOnClick
            >
              <button
                type="button"
                className="dsh-conv__icon-btn"
                aria-label={detailsOpen ? text('收起运行详情', 'Hide run details') : text('展开运行详情', 'Show run details')}
                aria-pressed={detailsOpen}
                onClick={onToggleDetails}
              >
                <PanelRight size={15} strokeWidth={1.8} />
              </button>
            </Tooltip>
          </div>
        </div>

        <div className="dsh-conv__tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'chat'}
            className={cx('dsh-conv__tab', activeTab === 'chat' && 'is-active')}
            onClick={() => onTabChange('chat')}
          >
            {text('对话', 'Chat')}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'trajectory'}
            className={cx(
              'dsh-conv__tab',
              activeTab === 'trajectory' && 'is-active',
            )}
            onClick={() => onTabChange('trajectory')}
          >
            {text('运行轨迹', 'Run timeline')}
          </button>
        </div>
      </div>}

      <div className="dsh-conv__body">
        <div
          ref={scroll}
          className="dsh-conv__scroll-body"
          data-conversation-scroll
          onScroll={measure}
        >
          <div
            className={cx(
              'dsh-conv__view-area',
              fullBleed && 'is-full-bleed',
            )}
          >
            {children}
          </div>
          {/* 零高度的粘性槽位：控件靠负外边距进入视口，不撑长 scrollHeight。
              槽位钉在输入座位之上（座位的实测高度由上面的观察器发布）。 */}
          {showToBottom && (
            <div className="dsh-conv__to-bottom-slot">
              <button
                type="button"
                className="dsh-conv__to-bottom"
                aria-label={text('回到底部', 'Jump to latest')}
                onClick={scrollToBottom}
              >
                <ArrowDown size={16} />
              </button>
            </div>
          )}
          <div
            ref={seatRef}
            className={cx(
              'dsh-conv__composer-seat',
              phase === 'hero' && 'dsh-conv__composer-hero',
            )}
          >
            {seat}
          </div>
        </div>
        {phase === 'active' && !fullBleed && (['left', 'right'] as const).map((side) => (
          <WidthHandle
            key={side}
            side={side}
            onStart={onHandleStart}
            onDrag={onHandleDrag}
            onCommit={onHandleCommit}
            onEnd={onHandleEnd}
          />
        ))}
      </div>
    </div>
  )
}
