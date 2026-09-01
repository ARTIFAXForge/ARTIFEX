import { EM_DASH, formatInteger, formatPercent } from './formatting.ts'
import './dataDisplay.css'
import { useUiLanguage } from '../../i18n/uiLanguage'

/**
 * 排行条默认中性，只给一根上色。
 *
 * 八根同色是一堵墙——重复八次的颜色不再携带信息，长度本身已经表达了排序。所以
 * 底色留中性，彩色只标出真正要被挑出来的那一根：`lead` 是排第一的，`low` 是一组
 * 里最低的。两者都是可从数据直接读出的事实，不是前端自己定的阈值判断。
 */
export function BarRow({
  label,
  caption,
  value,
  max,
  emphasis,
}: {
  label: string
  caption: string
  value: number
  max: number
  emphasis?: 'lead' | 'low'
}) {
  const ratio = max > 0 ? Math.min(1, Math.max(0, value / max)) : 0

  return (
    <li className="insight-board__bar-row">
      <span className="insight-board__bar-label">{label}</span>
      <span
        className={`insight-board__bar${
          emphasis ? ` insight-board__bar--${emphasis}` : ''
        }`}
        aria-hidden="true"
      >
        <span style={{ inlineSize: `${(ratio * 100).toFixed(2)}%` }} />
      </span>
      <span className="insight-board__bar-value">{caption}</span>
    </li>
  )
}

/**
 * 漏斗的每一级都按同一个基数（发现条目）取宽度，这样「17,174 个新候选只落地
 * 87 个岗位」这类塌缩是看得见的；转化率则按各自的上一级算，写在右侧。
 */
export function FunnelRow({
  label,
  value,
  base,
  parentLabel,
  parentValue,
  tone,
  nested = false,
}: {
  label: string
  value: number
  base: number
  parentLabel?: string
  parentValue?: number
  /** 与按日柱状图共用一套语义色：进入下一环节的用强调色，落地成岗位的用图谱岗位色。 */
  tone: 'base' | 'dropped' | 'candidate' | 'job' | 'failed'
  nested?: boolean
}) {
  const { text } = useUiLanguage()
  const width = base > 0 ? Math.min(1, Math.max(0, value / base)) : 0
  const share =
    parentValue !== undefined && parentValue > 0
      ? `${text('占', 'of ')}${parentLabel} ${formatPercent(value / parentValue, 1)}`
      : null

  return (
    <li
      className={`insight-board__funnel-row insight-board__funnel-row--${tone}${
        nested ? ' is-nested' : ''
      }`}
    >
      <span className="insight-board__funnel-label">{label}</span>
      <span className="insight-board__funnel-count">{formatInteger(value)}</span>
      <span className="insight-board__funnel-track" aria-hidden="true">
        <span style={{ inlineSize: `${(width * 100).toFixed(3)}%` }} />
      </span>
      <span className="insight-board__funnel-share">{share ?? EM_DASH}</span>
    </li>
  )
}

export type StackSegment = {
  key: string
  label: string
  value: number
  /**
   * 语义色，取自 tokens.css 已有的状态色族与图谱类别色，不新造令牌。
   * 图例始终写出真实计数与占比，颜色只是加速扫视，不是唯一信息通道。
   */
  tone: 'ok' | 'info' | 'active' | 'muted' | 'faint' | 'danger' | 'danger-soft'
}

/**
 * 单条水平堆叠条 + 明细图例。图例始终写出真实计数和占比，条本身只是辅助，
 * 因此不依赖颜色也能读。
 */
export function StackedBar({
  segments,
  caption,
}: {
  segments: StackSegment[]
  caption: string
}) {
  const total = segments.reduce((sum, segment) => sum + segment.value, 0)
  const visible = segments.filter((segment) => segment.value > 0)

  if (total <= 0) {
    return <p className="insight-board__empty">{caption}</p>
  }

  return (
    <div className="insight-board__stack">
      <div className="insight-board__stack-bar" aria-hidden="true">
        {visible.map((segment) => (
          <span
            key={segment.key}
            className={`insight-board__stack-seg insight-board__stack-seg--${segment.tone}`}
            style={{ inlineSize: `${((segment.value / total) * 100).toFixed(3)}%` }}
          />
        ))}
      </div>
      <ul className="insight-board__stack-legend">
        {visible.map((segment) => (
          <li key={segment.key}>
            <span
              className={`insight-board__swatch insight-board__swatch--${segment.tone}`}
              aria-hidden="true"
            />
            <span className="insight-board__stack-name">{segment.label}</span>
            <strong>{formatInteger(segment.value)}</strong>
            <small>{formatPercent(segment.value / total, 1)}</small>
          </li>
        ))}
      </ul>
    </div>
  )
}
