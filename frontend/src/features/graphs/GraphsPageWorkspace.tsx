import type { CSSProperties, KeyboardEvent } from 'react'
import {
  Download,
  GripVertical,
  Network,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  Search,
} from 'lucide-react'

import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
} from '../../components/workspace/ResourceWorkspace'
import { getWorkspaceHref } from '../../components/navigation/workspaceLocation'
import type { GraphHops } from '../../components/navigation/graphRouteQuery'
import { GraphApiErrorNotice } from './GraphApiErrorNotice'
import { GraphCanvas } from './GraphCanvas'
import { GraphExplorer } from './GraphExplorer'
import { SnapshotCompositionOverview } from './SnapshotCompositionOverview'
import {
  getGraphPanelAriaMaxWidth,
  graphPanelMinWidth,
} from './graphLayout'
import type { GraphsPageController } from './useGraphsPageController'
import { useUiLanguage } from '../../i18n/uiLanguage'

function formatDateTime(value: string, locale = 'zh-CN'): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat(locale, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date)
}

function SnapshotContextBar({ controller }: { controller: GraphsPageController }) {
  const { locale, text } = useUiLanguage()
  const { jobDirect, props, setIsCreateSnapshotOpen, snapshot } = controller
  const hasSource = snapshot.state.status === 'success' || snapshot.state.status === 'loading'
  return (
    <div className="graphs-context-bar">
      {props.showBreadcrumb && (
        <nav className="graphs-breadcrumb" aria-label={text('图谱下钻路径', 'Graph drill-down path')}>
          <button type="button" aria-current="page" onClick={props.onOpenOverview}>
            {text('全景', 'Overview')}
          </button>
        </nav>
      )}
      {hasSource && (
        <div
          className="graphs-snapshot-source"
          aria-label={snapshot.state.status === 'success' ? text('全景数据来源', 'Overview data source') : text('全景读取状态', 'Overview loading status')}
        >
          <div className="graphs-snapshot-source__line">
            <p>
              {snapshot.state.status === 'success'
                ? text(`快照时间 ${formatDateTime(snapshot.state.data.created_at, locale)}`, `Snapshot time ${formatDateTime(snapshot.state.data.created_at, locale)}`)
                : text('正在读取全景快照……', 'Loading overview snapshot…')}
            </p>
            <div className="graphs-snapshot-actions" aria-label={text('全景操作', 'Overview actions')}>
              <button type="button" onClick={jobDirect.open}>
                <Search size={13} aria-hidden="true" /> {text('岗位直达', 'Open job')}
              </button>
              {props.canRebuild && (
                <button type="button" onClick={() => setIsCreateSnapshotOpen(true)}>
                  {text('创建新快照', 'Create snapshot')}
                </button>
              )}
              {snapshot.state.status === 'success' && (
                <button
                  type="button"
                  onClick={() => {
                    if (snapshot.state.status === 'success') {
                      controller.downloadSnapshot(snapshot.state.data)
                    }
                  }}
                >
                  <Download size={13} aria-hidden="true" /> {text('下载快照', 'Download snapshot')}
                </button>
              )}
            </div>
          </div>
          {snapshot.state.status === 'success' && (
            <p className="graphs-snapshot-source__stats">
              <strong>{snapshot.state.data.nodes.length.toLocaleString(locale)}</strong> {text('节点', 'nodes')}
              <span aria-hidden="true"> · </span>
              <strong>{snapshot.state.data.edges.length.toLocaleString(locale)}</strong> {text('关系', 'edges')}
              <span aria-hidden="true"> · </span>
              <strong>{snapshot.state.data.stats.field_count.toLocaleString(locale)}</strong> {text('个领域', 'fields')}
            </p>
          )}
        </div>
      )}
    </div>
  )
}

function SnapshotOverviewPanel({ controller }: { controller: GraphsPageController }) {
  const { text } = useUiLanguage()
  const { jobDirect, panel, props, setIsCreateSnapshotOpen, snapshot } = controller
  const { snapshotOverviewRef } = panel
  if (snapshot.state.status === 'loading') {
    return <ResourceFeedback tone="loading">{text('正在读取全景快照……', 'Loading overview snapshot…')}</ResourceFeedback>
  }
  if (snapshot.state.status === 'success') {
    return (
      <section
        ref={snapshotOverviewRef}
        className="graphs-snapshot-summary"
        aria-label={text('快照全景', 'Snapshot overview')}
        tabIndex={-1}
      >
        <SnapshotCompositionOverview
          snapshot={snapshot.state.data}
          onOpenField={props.onOpenField}
        />
      </section>
    )
  }
  if (snapshot.state.status === 'error') {
    return (
      <GraphApiErrorNotice
        error={snapshot.state.error}
        classifyOptions={{
          resource: text('图谱快照', 'graph snapshot'),
          resourceKind: 'snapshot',
          notFoundActions: [{
            kind: 'navigate',
            label: text('回到快照目录', 'Back to snapshot directory'),
            href: getWorkspaceHref('graphs'),
          }],
        }}
        onRetry={snapshot.retry}
        extraActions={(
          <button className="rw-button" type="button" onClick={jobDirect.open}>
            <Search size={15} aria-hidden="true" /> {text('岗位直达', 'Open job')}
          </button>
        )}
      />
    )
  }
  return (
    <ResourceEmpty
      title={text('暂无全景快照', 'No overview snapshot')}
      description={text('创建快照后即可查看全景。', 'Create a snapshot to view the overview.')}
      action={(
        <div className="graphs-dialog-actions">
          {props.canRebuild ? (
            <button type="button" className="is-primary" onClick={() => setIsCreateSnapshotOpen(true)}>
              {text('创建快照', 'Create snapshot')}
            </button>
          ) : null}
          <button type="button" onClick={jobDirect.open}>
            <Search size={13} aria-hidden="true" /> {text('岗位直达', 'Open job')}
          </button>
        </div>
      )}
    />
  )
}

function GraphsPrimaryPanel({ controller }: { controller: GraphsPageController }) {
  const { text } = useUiLanguage()
  const { props } = controller
  return (
    <div id="graphs-split-panel" className="graphs-split__panel" aria-label={text('能力图谱页面内容', 'Capability graph page')}>
      <ResourcePageHeader
        icon={Network}
        headingId="graphs-heading"
        eyebrow="Knowledge projection"
        title={text('能力图谱', 'Capability graph')}
      />
      <div className={`rw-graph-studio rw-graph-studio--${controller.isSnapshotView ? 'snapshots' : 'explore'}`}>
        <div className="rw-graph-studio__canvas">
          {controller.isSnapshotView ? (
            <SnapshotOverviewPanel controller={controller} />
          ) : (
            <GraphExplorer
              graphField={props.graphField}
              graphJobId={props.graphJobId}
              colorMode={props.graphColor}
              viewMode={props.graphView}
              hops={props.graphHops}
              searchQuery={props.graphSearch}
              onColorModeChange={(mode) => props.onGraphColorChange?.(
                mode === 'technology' ? 'tech' : 'level',
              )}
              onViewModeChange={props.onGraphViewChange}
              onHopsChange={(hops) => props.onGraphHopsChange?.(hops as GraphHops)}
              onSearchQueryChange={props.onGraphSearchChange}
              showBreadcrumb={props.showBreadcrumb}
              onOpenOverview={props.onOpenOverview}
              onOpenField={props.onOpenField}
              onOpenJob={props.onOpenJob}
              onManualQuery={controller.handleAdvancedGraphQuery}
            />
          )}
        </div>
      </div>
    </div>
  )
}

function handleResizerKeyDown(
  event: KeyboardEvent<HTMLButtonElement>,
  controller: GraphsPageController,
) {
  const { panel } = controller
  if (event.key === 'ArrowLeft') {
    event.preventDefault()
    panel.adjustGraphPanelWidth(-32)
  } else if (event.key === 'ArrowRight') {
    event.preventDefault()
    panel.adjustGraphPanelWidth(32)
  } else if (event.key === 'Home') {
    event.preventDefault()
    panel.setGraphPanelWidthWithinBounds(graphPanelMinWidth)
  } else if (event.key === 'End') {
    event.preventDefault()
    panel.setGraphPanelWidthWithinBounds(
      getGraphPanelAriaMaxWidth(panel.getGraphSplitWidth(), true),
    )
  }
}

function GraphPanelResizer({ controller }: { controller: GraphsPageController }) {
  const { text } = useUiLanguage()
  const { panel } = controller
  const {
    graphPanelAriaMaxWidth,
    graphPanelWidth,
    isCanvasStageAvailable,
    isGraphPanelVisible,
    setIsResizingGraphPanel,
  } = panel
  if (!isCanvasStageAvailable || !isGraphPanelVisible) return null
  return (
    <button
      type="button"
      className="graphs-split__resizer"
      role="separator"
      aria-label={text('调整图谱页面栏宽度', 'Resize graph page panel')}
      aria-orientation="vertical"
      aria-valuemin={graphPanelMinWidth}
      aria-valuemax={graphPanelAriaMaxWidth}
      aria-valuenow={graphPanelWidth}
      title={text('拖动调整页面栏宽度', 'Drag to resize the page panel')}
      onPointerDown={(event) => {
        event.preventDefault()
        setIsResizingGraphPanel(true)
      }}
      onKeyDown={(event) => handleResizerKeyDown(event, controller)}
    >
      <GripVertical size={14} aria-hidden="true" />
    </button>
  )
}

function GraphCanvasPanel({ controller }: { controller: GraphsPageController }) {
  const { text } = useUiLanguage()
  const { panel, snapshot } = controller
  const {
    collapseGraphCanvas,
    graphViewerTitleRef,
    isCanvasStageOpen,
    isGraphPanelVisible,
    toggleGraphCanvasVisibility,
    toggleGraphPanelVisibility,
  } = panel
  if (!isCanvasStageOpen || snapshot.state.status !== 'success') return null
  return (
    <section
      id="graphs-split-canvas"
      className="graphs-split__canvas graphs-immersive-canvas"
      aria-labelledby="graphs-split-canvas-title"
    >
      <header className="graphs-split__canvas-bar graphs-immersive-canvas__bar">
        <nav
          className="graphs-split__canvas-identity graphs-immersive-canvas__breadcrumb"
          aria-label={text('图谱查看路径', 'Graph viewing path')}
        >
          <button type="button" onClick={collapseGraphCanvas} title={text('返回能力图谱概览', 'Back to graph overview')}>
            {text('能力图谱', 'Capability graph')}
          </button>
          <span aria-hidden="true">›</span>
          <h2 id="graphs-split-canvas-title" ref={graphViewerTitleRef} tabIndex={-1}>
            {text('星云图谱', 'Nebula graph')}
          </h2>
        </nav>
        <div className="graphs-split__canvas-actions graphs-immersive-canvas__actions">
          <div className="graphs-immersive-canvas__panel-actions">
            <button
              type="button"
              className="graphs-split__icon-button"
              onClick={toggleGraphPanelVisibility}
              aria-controls="graphs-split-panel"
              aria-label={isGraphPanelVisible ? text('隐藏图谱页面栏', 'Hide graph page panel') : text('显示图谱页面栏', 'Show graph page panel')}
              title={`${isGraphPanelVisible ? text('隐藏', 'Hide') : text('显示', 'Show')} ${text('图谱页面栏', 'graph page panel')} (Ctrl+Alt+B)`}
            >
              {isGraphPanelVisible
                ? <PanelLeftClose size={15} aria-hidden="true" />
                : <PanelLeftOpen size={15} aria-hidden="true" />}
            </button>
            <button
              type="button"
              className="graphs-split__icon-button"
              onClick={toggleGraphCanvasVisibility}
              aria-controls="graphs-split-canvas"
              aria-expanded={isCanvasStageOpen}
              aria-label={isCanvasStageOpen ? text('收起图谱栏', 'Collapse graph panel') : text('展开图谱栏', 'Expand graph panel')}
              title={`${isCanvasStageOpen ? text('收起', 'Collapse') : text('展开', 'Expand')} ${text('图谱栏', 'graph panel')} (Ctrl+Alt+G)`}
            >
              {isCanvasStageOpen
                ? <PanelRightClose size={15} aria-hidden="true" />
                : <PanelRightOpen size={15} aria-hidden="true" />}
            </button>
          </div>
        </div>
      </header>
      <div className="graphs-split__canvas-body graphs-immersive-canvas__body">
        <GraphCanvas
          key={`${snapshot.state.data.snapshot_id}:${snapshot.state.data.created_at}:${snapshot.state.data.nodes.length}:${snapshot.state.data.edges.length}`}
          snapshot={snapshot.state.data}
          allowDisclosureModeSwitch
          allowColorModeSwitch
          colorMode={controller.props.graphColor === 'kind'
            ? 'kind'
            : controller.props.graphColor === 'level' ? 'level' : 'technology'}
          viewMode={controller.props.graphView}
          hops={controller.props.graphHops}
          searchQuery={controller.props.graphSearch}
          onViewModeChange={controller.props.onGraphViewChange}
          onColorModeChange={(mode) => controller.props.onGraphColorChange?.(
            mode === 'kind' ? 'kind' : mode === 'level' ? 'level' : 'tech',
          )}
          onHopsChange={(hops) => controller.props.onGraphHopsChange?.(hops as GraphHops)}
          onSearchQueryChange={controller.props.onGraphSearchChange}
          immersiveHint={text('按 Esc 收起图谱栏。', 'Press Esc to collapse the graph panel.')}
          onDrillDownNode={controller.handleCanvasDrillDown}
        />
      </div>
    </section>
  )
}

export function GraphsPageWorkspace({ controller }: { controller: GraphsPageController }) {
  const { text } = useUiLanguage()
  const { panel } = controller
  const {
    expandGraphCanvas,
    graphPanelWidth,
    graphSplitRef,
    isCanvasCollapsed,
    isCanvasStageAvailable,
    isGraphPanelVisible,
    isResizingGraphPanel,
  } = panel
  const className = `graphs-split graphs-immersive-workspace${controller.isSnapshotView ? ' has-context' : ' is-drilldown'}`
    + `${isCanvasStageAvailable ? ' is-canvas-open' : ''}`
    + `${!isGraphPanelVisible ? ' is-panel-hidden' : ''}`
    + `${isCanvasCollapsed ? ' is-canvas-collapsed' : ''}`
    + `${isResizingGraphPanel ? ' is-resizing' : ''}`
  return (
    <div
      ref={graphSplitRef}
      className={className}
      style={{ '--graphs-panel-width': `${graphPanelWidth}px` } as CSSProperties}
      aria-label={text('能力图谱工作区', 'Capability graph workspace')}
      role="region"
    >
      {controller.isSnapshotView && <SnapshotContextBar controller={controller} />}
      <GraphsPrimaryPanel controller={controller} />
      <GraphPanelResizer controller={controller} />
      <GraphCanvasPanel controller={controller} />
      {isCanvasStageAvailable && isCanvasCollapsed && (
        <button
          type="button"
          className="graphs-split__canvas-toggle"
          onClick={expandGraphCanvas}
          aria-controls="graphs-split-canvas"
          aria-label={text('显示图谱栏', 'Show graph panel')}
          title={text('显示/隐藏图谱栏（Ctrl+Alt+G）', 'Show or hide graph panel (Ctrl+Alt+G)')}
        >
          <PanelRightOpen size={15} aria-hidden="true" /> {text('显示图谱', 'Show graph')}
        </button>
      )}
    </div>
  )
}
