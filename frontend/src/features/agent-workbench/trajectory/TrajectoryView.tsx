import { useMemo, useState } from 'react'
import { Search } from 'lucide-react'
import type { AgentTimelineEvent } from '../../agent/types'
import { cx } from '../ui/cx'
import {
  buildTrajectoryRows,
  formatOffset,
  type TrajectoryRowKind,
} from '../workbenchLogic'
import './trajectory.css'

const filters: readonly { id: TrajectoryRowKind; label: string }[] = [
  { id: 'system', label: '系统' },
  { id: 'user', label: '人工' },
  { id: 'tool', label: '工具' },
  { id: 'context', label: '上下文' },
  { id: 'message', label: '结论' },
]

export type TrajectoryViewProps = {
  events: AgentTimelineEvent[]
  /** 从对话页「在运行轨迹中查看」跳过来时高亮的调用 ID。 */
  highlightCallId?: string | null
}

/**
 * 运行轨迹账本。
 *
 * 一条事件一行，不折叠：这一页存在的意义就是按发生顺序看到全部；折叠视图在
 * 对话页已经有了。
 *
 * 三个控件都作用在同一份投影上：类型过滤（可多选，全不选＝全显示）、搜索
 * （对文本与标签做子串匹配）、以及时间列在「时钟」与「相对首事件」之间切换。
 * 过滤掉多少条会写在标题行上——静默截断会让人以为「就这么多」。
 */
export function TrajectoryView({
  events,
  highlightCallId = null,
}: TrajectoryViewProps) {
  const [active, setActive] = useState<Set<TrajectoryRowKind>>(new Set())
  const [query, setQuery] = useState('')
  const [relative, setRelative] = useState(false)

  const rows = useMemo(() => buildTrajectoryRows(events), [events])
  const needle = query.trim().toLowerCase()
  const visible = useMemo(
    () =>
      rows.filter((row) => {
        if (active.size > 0 && !active.has(row.kind)) return false
        if (needle === '') return true
        return (
          row.text.toLowerCase().includes(needle) ||
          row.tag.toLowerCase().includes(needle)
        )
      }),
    [active, needle, rows],
  )

  function toggle(kind: TrajectoryRowKind): void {
    setActive((current) => {
      const next = new Set(current)
      if (next.has(kind)) next.delete(kind)
      else next.add(kind)
      return next
    })
  }

  const hidden = rows.length - visible.length

  return (
    <div className="dsh-traj">
      <div className="dsh-traj__toolbar">
        <div className="dsh-traj__toolbar-inner">
          <div className="dsh-traj__filters">
            {filters.map((filter) => (
              <button
                key={filter.id}
                type="button"
                className="dsh-traj__toggle"
                aria-pressed={active.has(filter.id)}
                onClick={() => toggle(filter.id)}
              >
                {filter.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            className="dsh-traj__switch"
            aria-pressed={relative}
            onClick={() => setRelative((state) => !state)}
          >
            <span
              className="dsh-traj__switch-track"
              data-on={relative}
              aria-hidden="true"
            >
              <span className="dsh-traj__switch-thumb" />
            </span>
            相对时间
          </button>

          <label className="dsh-traj__search">
            <Search size={12} aria-hidden="true" />
            <input
              type="search"
              value={query}
              placeholder="搜索事件"
              aria-label="搜索运行轨迹"
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
        </div>
      </div>

      <div className="dsh-traj__ledger">
        {rows.length === 0 ? (
          <div className="dsh-traj__empty">
            这次运行还没有事件。开始一次任务后，每一步都会记在这里。
          </div>
        ) : (
          <>
            <div className="dsh-traj__group-title">
              <span>
                共 {rows.length} 条事件
                {hidden > 0 ? ` · 已按筛选隐藏 ${hidden} 条` : ''}
              </span>
            </div>
            {visible.map((row) => (
              <div
                key={row.key}
                className={cx(
                  'dsh-traj__row',
                  highlightCallId !== null &&
                    row.text.includes(highlightCallId) &&
                    'is-selected',
                )}
              >
                <span className="dsh-traj__index">{row.index}</span>
                <span className="dsh-traj__tag-slot">
                  <span className="dsh-traj__tag" data-kind={row.kind}>
                    {row.tag}
                  </span>
                </span>
                <span className="dsh-traj__text" title={row.text}>
                  {row.text}
                </span>
                <span className="dsh-traj__trailing">
                  <span className="dsh-traj__metric">{row.metric ?? ''}</span>
                  <span className="dsh-traj__time">
                    {relative ? formatOffset(row.offsetMs) : row.time}
                  </span>
                </span>
              </div>
            ))}
            {visible.length === 0 && (
              <div className="dsh-traj__empty">没有匹配的事件。</div>
            )}
          </>
        )}
      </div>
    </div>
  )
}
