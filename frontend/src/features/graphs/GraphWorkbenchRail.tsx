import { useRef } from 'react'
import { GripVertical } from 'lucide-react'

import {
  graphHopChoices,
  type GraphColorMode,
  type GraphHops,
  type GraphViewMode,
} from '../../components/navigation/graphRouteQuery.ts'
import {
  graphRailMaxWidth,
  graphRailMinWidth,
} from './graphPreferences.ts'
import type { GraphRouteState } from './useGraphRoute.ts'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'

const viewOptions: { value: GraphViewMode; label: string }[] = [
  { value: 'graph', label: '图谱' },
  { value: 'table', label: '表格' },
]

const colorOptions: { value: GraphColorMode; label: string }[] = [
  { value: 'kind', label: '类型' },
  { value: 'tech', label: '技术栈' },
  { value: 'level', label: '层级' },
]

type GraphWorkbenchRailProps = {
  graphRoute: GraphRouteState
  recentSnapshots: string[]
  railWidth: number
  onRailWidthChange: (width: number) => void
}

function GraphWorkbenchRailResizer({
  railWidth,
  onRailWidthChange,
}: Pick<GraphWorkbenchRailProps, 'railWidth' | 'onRailWidthChange'>) {
  const { text } = useUiLanguage()
  const railResizerRef = useRef<HTMLButtonElement>(null)
  const dragRef = useRef<{ startX: number; startWidth: number } | null>(null)

  return (
    <button
      type="button"
      className="graph-workbench__rail-resizer"
      role="separator"
      aria-label={text('调整上下文栏宽度', 'Resize context rail')}
      aria-orientation="vertical"
      aria-valuemin={graphRailMinWidth}
      aria-valuemax={graphRailMaxWidth}
      aria-valuenow={railWidth}
      onPointerDown={(event) => {
        event.preventDefault()
        dragRef.current = { startX: event.clientX, startWidth: railWidth }
        railResizerRef.current?.setPointerCapture(event.pointerId)
      }}
      onPointerMove={(event) => {
        const drag = dragRef.current
        if (!drag) return
        onRailWidthChange(drag.startWidth + event.clientX - drag.startX)
      }}
      onPointerUp={(event) => {
        dragRef.current = null
        if (railResizerRef.current?.hasPointerCapture(event.pointerId)) {
          railResizerRef.current.releasePointerCapture(event.pointerId)
        }
      }}
      onPointerCancel={() => { dragRef.current = null }}
      ref={railResizerRef}
      onKeyDown={(event) => {
        if (event.key === 'ArrowLeft') {
          event.preventDefault()
          onRailWidthChange(railWidth - 24)
        } else if (event.key === 'ArrowRight') {
          event.preventDefault()
          onRailWidthChange(railWidth + 24)
        } else if (event.key === 'Home') {
          event.preventDefault()
          onRailWidthChange(graphRailMinWidth)
        } else if (event.key === 'End') {
          event.preventDefault()
          onRailWidthChange(graphRailMaxWidth)
        }
      }}
    >
      <GripVertical size={13} aria-hidden="true" />
    </button>
  )
}

/**
 * ContextRail：随层级换内容的常驻左栏。
 *
 * 这里的每一个控件写的都是 **URL 态**——view / color / hops / q 全部经
 * `patchQuery` 落到地址栏（replaceState，调筛选不该压历史）。所以「我现在看到的
 * 这一屏」永远能整条分享出去，而不是只分享到页面而丢掉视角。
 */
export function GraphWorkbenchRail({
  graphRoute,
  recentSnapshots,
  railWidth,
  onRailWidthChange,
}: GraphWorkbenchRailProps) {
  const { text } = useUiLanguage()
  const isLensLevel = graphRoute.level === 'field'
    || graphRoute.level === 'job'
    || graphRoute.level === 'skill'

  return (
    <aside className="graph-workbench__rail" aria-label={text('图谱上下文', 'Graph context')}>
      <section aria-labelledby="graph-workbench-view-title">
        <h2 id="graph-workbench-view-title">{text('视图', 'View')}</h2>
        <div className="rw-segmented" role="group" aria-label={text('画布视图', 'Canvas view')}>
          {viewOptions.map((option) => (
            <button
              key={option.value}
              type="button"
              className={(graphRoute.query.view ?? 'graph') === option.value
                ? 'is-active'
                : undefined}
              aria-pressed={(graphRoute.query.view ?? 'graph') === option.value}
              onClick={() => graphRoute.patchQuery({ view: option.value })}
            >
              {option.value === 'graph' ? text('图谱', 'Graph') : text('表格', 'Table')}
            </button>
          ))}
        </div>

        <div className="rw-segmented" role="group" aria-label={text('节点着色', 'Node coloring')}>
          {colorOptions.map((option) => (
            <button
              key={option.value}
              type="button"
              className={(graphRoute.query.color ?? 'kind') === option.value
                ? 'is-active'
                : undefined}
              aria-pressed={(graphRoute.query.color ?? 'kind') === option.value}
              onClick={() => graphRoute.patchQuery({ color: option.value })}
            >
              {option.value === 'kind' ? text('类型', 'Type') : option.value === 'tech' ? text('技术栈', 'Technology') : text('层级', 'Level')}
            </button>
          ))}
        </div>

        {isLensLevel && (
          <div className="rw-segmented" role="group" aria-label={text('展开跳数', 'Expansion depth')}>
            {graphHopChoices.map((hops) => (
              <button
                key={hops}
                type="button"
                className={(graphRoute.query.hops ?? 1) === hops ? 'is-active' : undefined}
                aria-pressed={(graphRoute.query.hops ?? 1) === hops}
                onClick={() => graphRoute.patchQuery({ hops: hops as GraphHops })}
              >
                {hops} {text('跳', hops === 1 ? 'hop' : 'hops')}
              </button>
            ))}
          </div>
        )}

        <label className="graph-workbench__rail-search">
          <span>{text('筛选节点', 'Filter nodes')}</span>
          <input
            type="search"
            value={graphRoute.query.q ?? ''}
            placeholder={text('按名称过滤', 'Filter by name')}
            onChange={(event) => graphRoute.patchQuery({ q: event.target.value })}
          />
        </label>
      </section>

      {recentSnapshots.length > 0 && (
        <section aria-labelledby="graph-workbench-recent-title">
          <h2 id="graph-workbench-recent-title">{text('最近快照', 'Recent snapshots')}</h2>
          <ul className="graph-workbench__rail-list">
            {recentSnapshots.map((snapshotId) => (
              <li key={snapshotId}>
                <button
                  type="button"
                  aria-current={snapshotId === graphRoute.snapshotId ? 'true' : undefined}
                  onClick={() => graphRoute.openSnapshot(snapshotId)}
                >
                  {snapshotId}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      {/*
        宽度是会话态：它只属于这台设备上的这个人，进 URL 只会污染分享出去的链接。
        所以拖宽走 useGraphPreferences 的 localStorage，不走 history。
      */}
      <GraphWorkbenchRailResizer
        railWidth={railWidth}
        onRailWidthChange={onRailWidthChange}
      />
    </aside>
  )
}
