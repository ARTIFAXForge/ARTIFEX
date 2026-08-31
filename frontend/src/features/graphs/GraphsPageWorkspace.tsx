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
import { GraphApiErrorNotice } from './GraphApiErrorNotice'
import { GraphCanvas } from './GraphCanvas'
import { GraphExplorer } from './GraphExplorer'
import { SnapshotCompositionOverview } from './SnapshotCompositionOverview'
import {
  getGraphPanelAriaMaxWidth,
  graphPanelMinWidth,
} from './graphLayout'
import type { GraphsPageController } from './useGraphsPageController'

function formatDateTime(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('zh-CN', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date)
}

function SnapshotContextBar({ controller }: { controller: GraphsPageController }) {
  const { jobDirect, props, setIsCreateSnapshotOpen, snapshot } = controller
  const hasSource = snapshot.state.status === 'success' || snapshot.state.status === 'loading'
  return (
    <div className="graphs-context-bar">
      {props.showBreadcrumb && (
        <nav className="graphs-breadcrumb" aria-label="图谱下钻路径">
          <button type="button" aria-current="page" onClick={props.onOpenOverview}>
            全景
          </button>
        </nav>
      )}
      {hasSource && (
        <div
          className="graphs-snapshot-source"
          aria-label={snapshot.state.status === 'success' ? '全景数据来源' : '全景读取状态'}
        >
          <div className="graphs-snapshot-source__line">
            <p>
              {snapshot.state.status === 'success'
                ? `快照时间 ${formatDateTime(snapshot.state.data.created_at)}`
                : '正在读取全景快照……'}
            </p>
            <div className="graphs-snapshot-actions" aria-label="全景操作">
              <button type="button" onClick={jobDirect.open}>
                <Search size={13} aria-hidden="true" /> 岗位直达
              </button>
              {props.canRebuild && (
                <button type="button" onClick={() => setIsCreateSnapshotOpen(true)}>
                  创建新快照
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
                  <Download size={13} aria-hidden="true" /> 下载快照
                </button>
              )}
            </div>
          </div>
          {snapshot.state.status === 'success' && (
            <p className="graphs-snapshot-source__stats">
              <strong>{snapshot.state.data.nodes.length.toLocaleString('zh-CN')}</strong> 节点
              <span aria-hidden="true"> · </span>
              <strong>{snapshot.state.data.edges.length.toLocaleString('zh-CN')}</strong> 关系
              <span aria-hidden="true"> · </span>
              <strong>{snapshot.state.data.stats.field_count.toLocaleString('zh-CN')}</strong> 个领域
            </p>
          )}
        </div>
      )}
    </div>
  )
}

function SnapshotOverviewPanel({ controller }: { controller: GraphsPageController }) {
  const { jobDirect, panel, props, setIsCreateSnapshotOpen, snapshot } = controller
  const { snapshotOverviewRef } = panel
  if (snapshot.state.status === 'loading') {
    return <ResourceFeedback tone="loading">正在读取全景快照……</ResourceFeedback>
  }
  if (snapshot.state.status === 'success') {
    return (
      <section
        ref={snapshotOverviewRef}
        className="graphs-snapshot-summary"
        aria-label="快照全景"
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
          resource: '图谱快照',
          resourceKind: 'snapshot',
          notFoundActions: [{
            kind: 'navigate',
            label: '回到快照目录',
            href: getWorkspaceHref('graphs'),
          }],
        }}
        onRetry={snapshot.retry}
        extraActions={(
          <button className="rw-button" type="button" onClick={jobDirect.open}>
            <Search size={15} aria-hidden="true" /> 岗位直达
          </button>
        )}
      />
    )
  }
  return (
    <ResourceEmpty
      title="暂无全景快照"
      description="创建快照后即可查看全景。"
      action={(
        <div className="graphs-dialog-actions">
          {props.canRebuild ? (
            <button type="button" className="is-primary" onClick={() => setIsCreateSnapshotOpen(true)}>
              创建快照
            </button>
          ) : null}
          <button type="button" onClick={jobDirect.open}>
            <Search size={13} aria-hidden="true" /> 岗位直达
          </button>
        </div>
      )}
    />
  )
}

function GraphsPrimaryPanel({ controller }: { controller: GraphsPageController }) {
  const { props } = controller
  return (
    <div id="graphs-split-panel" className="graphs-split__panel" aria-label="能力图谱页面内容">
      <ResourcePageHeader
        icon={Network}
        headingId="graphs-heading"
        eyebrow="Knowledge projection"
        title="能力图谱"
      />
      <div className={`rw-graph-studio rw-graph-studio--${controller.isSnapshotView ? 'snapshots' : 'explore'}`}>
        <div className="rw-graph-studio__canvas">
          {controller.isSnapshotView ? (
            <SnapshotOverviewPanel controller={controller} />
          ) : (
            <GraphExplorer
              graphField={props.graphField}
              graphJobId={props.graphJobId}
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
      aria-label="调整图谱页面栏宽度"
      aria-orientation="vertical"
      aria-valuemin={graphPanelMinWidth}
      aria-valuemax={graphPanelAriaMaxWidth}
      aria-valuenow={graphPanelWidth}
      title="拖动调整页面栏宽度"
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
          aria-label="图谱查看路径"
        >
          <button type="button" onClick={collapseGraphCanvas} title="返回能力图谱概览">
            能力图谱
          </button>
          <span aria-hidden="true">›</span>
          <h2 id="graphs-split-canvas-title" ref={graphViewerTitleRef} tabIndex={-1}>
            星云图谱
          </h2>
        </nav>
        <div className="graphs-split__canvas-actions graphs-immersive-canvas__actions">
          <div className="graphs-immersive-canvas__panel-actions">
            <button
              type="button"
              className="graphs-split__icon-button"
              onClick={toggleGraphPanelVisibility}
              aria-controls="graphs-split-panel"
              aria-label={isGraphPanelVisible ? '隐藏图谱页面栏' : '显示图谱页面栏'}
              title={`${isGraphPanelVisible ? '隐藏' : '显示'}图谱页面栏（Ctrl+Alt+B）`}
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
              aria-label={isCanvasStageOpen ? '收起图谱栏' : '展开图谱栏'}
              title={`${isCanvasStageOpen ? '收起' : '展开'}图谱栏（Ctrl+Alt+G）`}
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
          immersiveHint="按 Esc 收起图谱栏。"
          onDrillDownNode={controller.handleCanvasDrillDown}
        />
      </div>
    </section>
  )
}

export function GraphsPageWorkspace({ controller }: { controller: GraphsPageController }) {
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
      aria-label="能力图谱工作区"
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
          aria-label="显示图谱栏"
          title="显示/隐藏图谱栏（Ctrl+Alt+G）"
        >
          <PanelRightOpen size={15} aria-hidden="true" /> 显示图谱
        </button>
      )}
    </div>
  )
}
