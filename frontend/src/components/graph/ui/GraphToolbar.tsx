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
import { useUiLanguage } from '../../../i18n/uiLanguage'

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
  const { locale, text } = useUiLanguage()
  return (
    <p className="graph-canvas__headline">
      {summary.isProgressive ? text('当前展开', 'Expanded') : text('当前显示', 'Current view')}{' '}
      <strong>{summary.nodeCount.toLocaleString(locale)}</strong> {text('个节点、', 'nodes, ')}
      <strong>{summary.edgeCount.toLocaleString(locale)}</strong> {text('条关系', 'relations')}
      {summary.hiddenByFilter > 0 && <span>· {text('筛选隐藏', 'Filtered')} {summary.hiddenByFilter}</span>}
      {summary.outsideHops > 0 && (
        <span>· {text('超出', 'Beyond')} {summary.maxHops} {text('跳', 'hops')} {summary.outsideHops}</span>
      )}
      {summary.awaitingExpansion > 0 && <span>· {text('待展开', 'Collapsed')} {summary.awaitingExpansion}</span>}
      {summary.showHint && (
        <span className="graph-canvas__headline-hint">
          {summary.isProgressive ? text('双击岗位或技能逐层展开', 'Double-click a job or skill to expand') : text('双击节点展开关系', 'Double-click a node to pivot')}
        </span>
      )}
    </p>
  )
}

function ZoomGroup({ zoom }: { zoom: GraphToolbarProps['zoom'] }): ReactNode {
  const { text } = useUiLanguage()
  const scale = useViewportScale(zoom.store)
  return (
    <div className="graph-canvas__zoom" role="group" aria-label={text('图谱缩放', 'Graph zoom')}>
      <button
        type="button"
        aria-label={text('缩小图谱', 'Zoom out')}
        onClick={zoom.onZoomOut}
        disabled={scale <= minZoom}
      >−</button>
      <output aria-label={text('当前缩放比例', 'Current zoom')}>{Math.round(scale * 100)}%</output>
      <button
        type="button"
        aria-label={text('放大图谱', 'Zoom in')}
        onClick={zoom.onZoomIn}
        disabled={scale >= maxZoom}
      >+</button>
      <button type="button" aria-label={text('重置图谱视图', 'Reset graph view')} onClick={zoom.onReset}>
        <span aria-hidden="true">↺</span>
      </button>
    </div>
  )
}

function AdvancedSettings({
  disclosure,
  colorAxis,
  zoom,
  layout,
}: Pick<GraphToolbarProps, 'disclosure' | 'colorAxis' | 'zoom' | 'layout'>): ReactNode {
  const { text } = useUiLanguage()
  return (
    <details className="graph-canvas__settings">
      <summary role="button">{text('显示设置', 'Display settings')}</summary>
      <div className="graph-canvas__settings-panel">
        {disclosure && (
          <section>
            <span className="graph-canvas__settings-label">{text('呈现方式', 'Presentation')}</span>
            <div
              className="graph-canvas__views graph-canvas__mode-switch"
              role="group"
              aria-label={text('图谱呈现模式', 'Graph display mode')}
            >
              <button
                type="button"
                aria-pressed={disclosure.value === 'overview'}
                className={disclosure.value === 'overview' ? 'is-active' : undefined}
                onClick={() => disclosure.onChange('overview')}
              >{text('星云全景', 'Panorama')}</button>
              <button
                type="button"
                aria-pressed={disclosure.value === 'progressive'}
                className={disclosure.value === 'progressive' ? 'is-active' : undefined}
                onClick={() => disclosure.onChange('progressive')}
              >{text('逐层展开', 'Progressive')}</button>
            </div>
          </section>
        )}
        {colorAxis && (
          <section>
            <span className="graph-canvas__settings-label">{text('颜色维度', 'Color dimension')}</span>
            <div
              className="graph-canvas__views graph-canvas__axis-switch"
              role="group"
              aria-label={text('图谱颜色维度', 'Graph color dimension')}
            >
              <button
                type="button"
                aria-pressed={colorAxis.value === 'technology'}
                className={colorAxis.value === 'technology' ? 'is-active' : undefined}
                onClick={() => colorAxis.onChange('technology')}
              >{text('按技术栈', 'Technology')}</button>
              <button
                type="button"
                aria-pressed={colorAxis.value === 'level'}
                className={colorAxis.value === 'level' ? 'is-active' : undefined}
                onClick={() => colorAxis.onChange('level')}
              >{text('按级别', 'Level')}</button>
            </div>
          </section>
        )}
        <section>
          <span className="graph-canvas__settings-label">{text('缩放', 'Zoom')}</span>
          <ZoomGroup zoom={zoom} />
        </section>
        <section>
          <span className="graph-canvas__settings-label">{text('布局', 'Layout')}</span>
          <div
            className="graph-canvas__simulation-controls"
            role="group"
            aria-label={text('图谱布局控制', 'Graph layout controls')}
          >
            <button
              type="button"
              aria-pressed={layout.isPaused}
              onClick={layout.onTogglePause}
            >
              {layout.isPaused ? text('继续布局', 'Resume layout') : text('暂停布局', 'Pause layout')}
            </button>
            <button
              type="button"
              aria-pressed={layout.showAllLabels}
              onClick={layout.onToggleLabels}
            >
              {layout.showAllLabels ? text('按缩放显示标签', 'Labels by zoom') : text('始终显示标签', 'Always show labels')}
            </button>
          </div>
        </section>
      </div>
    </details>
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
  const { text } = useUiLanguage()
  return (
    <div className="graph-canvas__toolbar">
      <Headline summary={summary} />
      <div className="graph-canvas__toolbar-actions">
        <div className="graph-canvas__search">
          <input
            type="search"
            value={search.value}
            placeholder={text('搜索节点', 'Search nodes')}
            aria-label={text('搜索图谱节点', 'Search graph nodes')}
            onChange={(event) => search.onChange(event.target.value)}
            onKeyDown={(event) => {
              if (event.key !== 'Enter') return
              event.preventDefault()
              search.onLocate()
            }}
          />
        </div>
        <div className="graph-canvas__views" role="group" aria-label={text('图谱视图', 'Graph view')}>
          <button
            type="button"
            aria-pressed={view.value === 'graph'}
            className={view.value === 'graph' ? 'is-active' : undefined}
            onClick={() => view.onChange('graph')}
          >{text('关系图', 'Graph')}</button>
          <button
            type="button"
            aria-pressed={view.value === 'table'}
            className={view.value === 'table' ? 'is-active' : undefined}
            onClick={() => view.onChange('table')}
          >{text('表格', 'Table')}</button>
        </div>
        <button className="graph-canvas__fit" type="button" onClick={layout.onFit}>
          {text('适应画布', 'Fit canvas')}
        </button>
        <AdvancedSettings
          disclosure={disclosure}
          colorAxis={colorAxis}
          zoom={zoom}
          layout={layout}
        />
      </div>
    </div>
  )
}
