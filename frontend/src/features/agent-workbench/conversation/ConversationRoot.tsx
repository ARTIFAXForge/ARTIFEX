import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ArrowDown, PanelRight, Pause, Play } from 'lucide-react'
import { cx } from '../ui/cx'
import { Tooltip } from '../ui/Tooltip'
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
  const root = useRef<HTMLDivElement | null>(null)
  const scroll = useRef<HTMLDivElement | null>(null)
  const seatRef = useRef<HTMLDivElement | null>(null)
  const atBottom = useRef(true)

  // 列宽 → CSS 变量。rAF 节流，拖拽栏宽时不至于每帧多跑一次布局；
  // 环境里没有 ResizeObserver（jsdom）就退回 window resize。
  useEffect(() => {
    const element = root.current
    if (element === null) return
    const publish = (): void => {
      const width = element.getBoundingClientRect().width
      if (width > 0) {
        element.style.setProperty('--dsh-conversation-column-width', `${width}px`)
      }
    }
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
  }, [])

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
      <div className="dsh-conv__header">
        <div className="dsh-conv__title-row">
          <div className="dsh-conv__crumbs">
            <span className="dsh-conv__crumb" title={title}>
              {title}
            </span>
          </div>
          {runPill}
          <div className="dsh-conv__header-actions">
            <Tooltip label="暂停运行" side="bottom" delayMs={500}>
              <button
                type="button"
                className="dsh-conv__icon-btn"
                aria-label="暂停运行"
                disabled={!canPause || isControlPending}
                onClick={onPause}
              >
                <Pause size={15} strokeWidth={1.8} />
              </button>
            </Tooltip>
            <Tooltip label="恢复运行" side="bottom" delayMs={500}>
              <button
                type="button"
                className="dsh-conv__icon-btn"
                aria-label="恢复运行"
                disabled={!canResume || isControlPending}
                onClick={onResume}
              >
                <Play size={15} strokeWidth={1.8} />
              </button>
            </Tooltip>
            <Tooltip
              label={detailsOpen ? '收起运行详情' : '展开运行详情'}
              side="bottom"
              delayMs={500}
            >
              <button
                type="button"
                className="dsh-conv__icon-btn"
                aria-label={detailsOpen ? '收起运行详情' : '展开运行详情'}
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
            对话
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
            运行轨迹
          </button>
        </div>
      </div>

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
                aria-label="回到底部"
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
      </div>
    </div>
  )
}
