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
  const isLensLevel = graphRoute.level === 'field'
    || graphRoute.level === 'job'
    || graphRoute.level === 'skill'

  return (
    <aside className="graph-workbench__rail" aria-label="图谱上下文">
      <section aria-labelledby="graph-workbench-view-title">
        <h2 id="graph-workbench-view-title">视图</h2>
        <div className="rw-segmented" role="group" aria-label="画布视图">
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
              {option.label}
            </button>
          ))}
        </div>

        <div className="rw-segmented" role="group" aria-label="节点着色">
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
              {option.label}
            </button>
          ))}
        </div>

        {isLensLevel && (
          <div className="rw-segmented" role="group" aria-label="展开跳数">
            {graphHopChoices.map((hops) => (
              <button
                key={hops}
                type="button"
                className={(graphRoute.query.hops ?? 1) === hops ? 'is-active' : undefined}
                aria-pressed={(graphRoute.query.hops ?? 1) === hops}
                onClick={() => graphRoute.patchQuery({ hops: hops as GraphHops })}
              >
                {hops} 跳
              </button>
            ))}
          </div>
        )}

        <label className="graph-workbench__rail-search">
          <span>筛选节点</span>
          <input
            type="search"
            value={graphRoute.query.q ?? ''}
            placeholder="按名称过滤"
            onChange={(event) => graphRoute.patchQuery({ q: event.target.value })}
          />
        </label>
      </section>

      {recentSnapshots.length > 0 && (
        <section aria-labelledby="graph-workbench-recent-title">
          <h2 id="graph-workbench-recent-title">最近快照</h2>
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
      <button
        type="button"
        className="graph-workbench__rail-resizer"
        role="separator"
        aria-label="调整上下文栏宽度"
        aria-orientation="vertical"
        aria-valuemin={graphRailMinWidth}
        aria-valuemax={graphRailMaxWidth}
        aria-valuenow={railWidth}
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
    </aside>
  )
}
