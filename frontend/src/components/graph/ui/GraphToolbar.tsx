/**
 * 画布工具条。
 *
 * 缩放比例是这里唯一需要读视口的地方，所以它**自己**用 `useSyncExternalStore`
 * 订阅倍率，而不是让宿主把视口提成 state 往下传：平移只改 x/y 不改 scale，
 * 快照选的是 `scale` 这个数，于是一整段拖拽平移不会触发任何 React 重渲染。
 */

import { useSyncExternalStore, type ReactNode } from 'react'

import { maxZoom, minZoom, type ViewportStore } from '../interaction/index.ts'
import type { GraphExplorerView } from '../model/index.ts'

export type GraphViewMode = 'graph' | 'table'
export type GraphDisclosureMode = 'overview' | 'progressive'

export type GraphToolbarSummary = {
  nodeCount: number
  edgeCount: number
  hiddenByFilter: number
  outsideHops: number
  awaitingExpansion: number
  maxHops: number
  isProgressive: boolean
  showHint: boolean
}

export type GraphToolbarProps = {
  summary: GraphToolbarSummary
  disclosure: {
    value: GraphDisclosureMode
    onChange: (mode: GraphDisclosureMode) => void
  } | null
  colorAxis: {
    value: GraphExplorerView
    onChange: (mode: GraphExplorerView) => void
  } | null
  search: {
    value: string
    onChange: (value: string) => void
    onLocate: () => void
  }
  view: { value: GraphViewMode; onChange: (mode: GraphViewMode) => void }
  zoom: {
    store: ViewportStore
    onZoomIn: () => void
    onZoomOut: () => void
    onReset: () => void
  }
  layout: {
    onFit: () => void
    isPaused: boolean
    onTogglePause: () => void
    showAllLabels: boolean
    onToggleLabels: () => void
  }
}

function useViewportScale(store: ViewportStore): number {
  const read = (): number => store.get().scale
  return useSyncExternalStore(store.subscribe, read, read)
}

function Headline({ summary }: { summary: GraphToolbarSummary }): ReactNode {
  return (
    <p className="graph-canvas__headline">
      {summary.isProgressive ? '当前展开' : '当前显示'}{' '}
      <strong>{summary.nodeCount.toLocaleString()}</strong> 个节点、
      <strong>{summary.edgeCount.toLocaleString()}</strong> 条关系
      {summary.hiddenByFilter > 0 && <span>· 筛选隐藏 {summary.hiddenByFilter}</span>}
      {summary.outsideHops > 0 && (
        <span>· 超出 {summary.maxHops} 跳 {summary.outsideHops}</span>
      )}
      {summary.awaitingExpansion > 0 && <span>· 待展开 {summary.awaitingExpansion}</span>}
      {summary.showHint && (
        <span className="graph-canvas__headline-hint">
          {summary.isProgressive ? '双击岗位或技能逐层展开' : '双击节点展开关系'}
        </span>
      )}
    </p>
  )
}

function ZoomGroup({ zoom }: { zoom: GraphToolbarProps['zoom'] }): ReactNode {
  const scale = useViewportScale(zoom.store)
  return (
    <div className="graph-canvas__zoom" role="group" aria-label="图谱缩放">
      <button
        type="button"
        aria-label="缩小图谱"
        onClick={zoom.onZoomOut}
        disabled={scale <= minZoom}
      >−</button>
      <output aria-label="当前缩放比例">{Math.round(scale * 100)}%</output>
      <button
        type="button"
        aria-label="放大图谱"
        onClick={zoom.onZoomIn}
        disabled={scale >= maxZoom}
      >+</button>
      <button type="button" aria-label="重置图谱视图" onClick={zoom.onReset}>
        <span aria-hidden="true">↺</span>
      </button>
    </div>
  )
}

export function GraphToolbar({
  summary,
  disclosure,
  colorAxis,
  search,
  view,
  zoom,
  layout,
}: GraphToolbarProps): ReactNode {
  return (
    <div className="graph-canvas__toolbar">
      <Headline summary={summary} />
      <div className="graph-canvas__toolbar-actions">
        {disclosure && (
          <div
            className="graph-canvas__views graph-canvas__mode-switch"
            role="group"
            aria-label="图谱呈现模式"
          >
            <button
              type="button"
              aria-pressed={disclosure.value === 'overview'}
              className={disclosure.value === 'overview' ? 'is-active' : undefined}
              onClick={() => disclosure.onChange('overview')}
            >星云全景</button>
            <button
              type="button"
              aria-pressed={disclosure.value === 'progressive'}
              className={disclosure.value === 'progressive' ? 'is-active' : undefined}
              onClick={() => disclosure.onChange('progressive')}
            >逐层展开</button>
          </div>
        )}
        {colorAxis && (
          <div
            className="graph-canvas__views graph-canvas__axis-switch"
            role="group"
            aria-label="图谱颜色维度"
          >
            <button
              type="button"
              aria-pressed={colorAxis.value === 'technology'}
              className={colorAxis.value === 'technology' ? 'is-active' : undefined}
              onClick={() => colorAxis.onChange('technology')}
            >按技术栈</button>
            <button
              type="button"
              aria-pressed={colorAxis.value === 'level'}
              className={colorAxis.value === 'level' ? 'is-active' : undefined}
              onClick={() => colorAxis.onChange('level')}
            >按级别</button>
          </div>
        )}
        <div className="graph-canvas__search">
          <input
            type="search"
            value={search.value}
            placeholder="搜索节点"
            aria-label="搜索图谱节点"
            onChange={(event) => search.onChange(event.target.value)}
            onKeyDown={(event) => {
              if (event.key !== 'Enter') return
              event.preventDefault()
              search.onLocate()
            }}
          />
        </div>
        <div className="graph-canvas__views" role="group" aria-label="图谱视图">
          <button
            type="button"
            aria-pressed={view.value === 'graph'}
            className={view.value === 'graph' ? 'is-active' : undefined}
            onClick={() => view.onChange('graph')}
          >关系图</button>
          <button
            type="button"
            aria-pressed={view.value === 'table'}
            className={view.value === 'table' ? 'is-active' : undefined}
            onClick={() => view.onChange('table')}
          >表格</button>
        </div>
        <ZoomGroup zoom={zoom} />
        <div
          className="graph-canvas__simulation-controls"
          role="group"
          aria-label="图谱布局控制"
        >
          <button type="button" onClick={layout.onFit}>适应画布</button>
          <button
            type="button"
            aria-pressed={layout.isPaused}
            onClick={layout.onTogglePause}
          >
            {layout.isPaused ? '继续布局' : '暂停布局'}
          </button>
          <button
            type="button"
            aria-pressed={layout.showAllLabels}
            onClick={layout.onToggleLabels}
          >
            {layout.showAllLabels ? '按缩放显示标签' : '始终显示标签'}
          </button>
        </div>
      </div>
    </div>
  )
}
