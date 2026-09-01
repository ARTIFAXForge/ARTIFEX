import type { ReactNode } from 'react'
import type { PanelStatus } from './usePanel.ts'
import './dataDisplay.css'
import { useUiLanguage } from '../../i18n/uiLanguage'

/**
 * `major` / `minor` 是待关注事项的严重度档位。这套主题里 `--state-warning` 被
 * 刻意做成中性灰，所以中间档改走 `--graph-axis-*` 这组真正的分类色；文字保持
 * 深墨色，颜色只落在圆点和描边上——琥珀做 11px 粗体只有 3.8:1，扛不住正文对比度。
 */
export type StatusTone = 'ok' | 'warn' | 'bad' | 'idle' | 'major' | 'minor'

export function StatusPill({
  tone,
  children,
}: {
  tone: StatusTone
  children: ReactNode
}) {
  return (
    <span className={`insight-board__status insight-board__status--${tone}`}>
      {children}
    </span>
  )
}

/**
 * 面板级提示。
 *
 * `failure` 用中性灰而不是错误红：看板里的「读取失败」全都是某个端点没应答，
 * 读者当场处理不了，喊到最大声没有价值，还会稀释真正该用红色的东西——真实的
 * 严重待关注事项、失败的采集运行、未达阈值的评测。红色留给「数据在说有问题」，
 * 不给「网络打了个嗝」。降色不等于掩盖：前缀写明「读取失败」，重试按钮照旧。
 */
export function PanelNotice({
  tone = 'idle',
  lead,
  children,
  onRetry,
}: {
  tone?: 'idle' | 'failure'
  lead?: string
  children: ReactNode
  onRetry?: () => void
}) {
  const { text } = useUiLanguage()
  return (
    <p
      className={`insight-board__notice insight-board__notice--${tone}`}
      role="status"
    >
      {lead && <strong>{lead}</strong>}
      <span>{children}</span>
      {onRetry && (
        <button className="rw-button" type="button" onClick={onRetry}>
          {text('重试', 'Retry')}
        </button>
      )}
    </p>
  )
}

export type PanelProps = {
  title: string
  headingId: string
  /** 数据来源与口径，图表和指标都必须标出来。 */
  source: string
  meta?: ReactNode
  status: PanelStatus
  error: string | null
  onRetry: () => void
  /**
   * 接口失败时仍然渲染的骨架。用于「这块由哪几项组成」本身就是结构信息的面板：
   * 读不到数值不等于该忘掉有哪三类评测、哪七项清洗指标。骨架只列名称并标注
   * 读取失败，不会替服务端编造任何取值。
   */
  fallback?: ReactNode
  children: ReactNode
}

export function Panel({
  title,
  headingId,
  source,
  meta,
  status,
  error,
  onRetry,
  fallback,
  children,
}: PanelProps) {
  const { text } = useUiLanguage()
  return (
    <section className="insight-board__panel" aria-labelledby={headingId}>
      <header className="insight-board__panel-head">
        <div className="insight-board__panel-title">
          <h2 id={headingId}>{title}</h2>
          {/*
            口径披露：每块面板都标出自己的数据来自哪个接口、按什么口径统计。
            这类页面同屏放着市场、运维、质量多种口径的数字，不标出处的话读者
            没有任何办法判断两个相邻的数值能不能相互印证。
          */}
          <p className="insight-board__panel-source">{source}</p>
        </div>
        {meta && <div className="insight-board__panel-meta">{meta}</div>}
      </header>
      {status === 'loading' && (
        <p className="insight-board__notice" role="status">
          {text('正在加载…', 'Loading…')}
        </p>
      )}
      {status === 'error' && (
        <>
          <PanelNotice tone="failure" lead={text('读取失败', 'Failed to load')} onRetry={onRetry}>
            {error ?? text('面板加载失败', 'Panel failed to load')}
          </PanelNotice>
          {fallback}
        </>
      )}
      {status === 'ready' && children}
    </section>
  )
}
