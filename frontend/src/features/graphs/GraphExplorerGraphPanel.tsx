import {
  ResourceEmpty,
  ResourceFeedback,
} from '../../components/workspace/ResourceWorkspace'
import { GraphApiErrorNotice } from './GraphApiErrorNotice'
import { GraphCanvas } from './GraphCanvas'
import type { GraphExplorerController } from './useGraphExplorerController'

function GraphPanelHeader({ controller }: { controller: GraphExplorerController }) {
  const { activeView, base, graph, setActiveView } = controller
  return (
    <header className="graph-explorer__graph-heading">
      <div>
        <span className="graph-explorer__eyebrow">
          {base.graphSource === 'job' ? 'Job projection' : 'Field projection'}
        </span>
        <h3 id="graph-live-heading">
          {base.graphSource === 'job' ? graph.resolvedJobName : graph.resolvedFieldName}
        </h3>
      </div>
      {graph.snapshot !== null && (
        <div className="graph-explorer__canvas-dock">
          <div className="graph-explorer__view-switch" role="group" aria-label="图谱颜色维度">
            <button
              type="button"
              aria-pressed={activeView === 'technology'}
              className={activeView === 'technology' ? 'is-active' : undefined}
              onClick={() => setActiveView('technology')}
            >
              按技术栈
            </button>
            <button
              type="button"
              aria-pressed={activeView === 'level'}
              className={activeView === 'level' ? 'is-active' : undefined}
              onClick={() => setActiveView('level')}
            >
              按级别
            </button>
          </div>
          <span
            className="graph-explorer__canvas-stats"
            aria-live="polite"
            title="画布筛选后的实时数量见画布工具条的「当前显示」。"
          >
            切片共 {graph.model?.nodes.length.toLocaleString() ?? 0} 个节点 · {graph.model?.edges.length.toLocaleString() ?? 0} 条关系
          </span>
        </div>
      )}
    </header>
  )
}

function GraphLegend({ controller }: { controller: GraphExplorerController }) {
  const { activeView, graph } = controller
  return (
    <details
      className="graph-explorer__legend"
      aria-label={activeView === 'technology' ? '技术栈图例' : '岗位级别图例'}
      open={graph.legend.length <= 4}
    >
      <summary>
        <span className="graph-explorer__legend-title">
          {activeView === 'technology' ? '技术栈图例' : '岗位级别图例'}
        </span>
        <span className="graph-explorer__legend-scope">切片全量</span>
      </summary>
      <div className="graph-explorer__legend-list">
        {graph.legend.length > 0
          ? graph.legend.map((item) => (
            <span key={item.key} className="graph-explorer__legend-item">
              <span
                className={`graph-explorer__legend-swatch graph-explorer__legend-swatch--${item.tokenIndex}`}
                aria-hidden="true"
              />
              {item.label} <small>{item.count}</small>
            </span>
          ))
          : (
            <span className="graph-explorer__legend-empty">
              当前图谱没有可用于该维度的节点
            </span>
          )}
      </div>
      <p className="graph-explorer__legend-note">
        计数按整片切片统计；画布筛选生效后的数量以工具条的「当前显示」为准。
      </p>
    </details>
  )
}

function GraphSnapshotResult({ controller }: { controller: GraphExplorerController }) {
  const { actions, activeView, base, graph } = controller
  if (graph.snapshot === null) return null

  return (
    <div className="graph-explorer__canvas-frame">
      <div className="graph-explorer__canvas">
        <GraphCanvas
          key={graph.snapshot.snapshot_id}
          snapshot={graph.snapshot}
          colorMode={activeView}
          allowDisclosureModeSwitch
          focusNodeId={base.graphSource === 'job' ? actions.focusedNodeId : null}
          onActiveNodeChange={actions.handleActiveNodeChange}
          onDrillDownNode={actions.handleNodeDrillDown}
        />
      </div>
      <GraphLegend controller={controller} />
    </div>
  )
}

function GraphResult({ controller }: { controller: GraphExplorerController }) {
  const { base, graph } = controller
  const hasSelection = base.selectedFieldCode !== '' || base.selectedJobId !== ''

  return (
    <>
      {!hasSelection && (
        <ResourceEmpty
          headingLevel={4}
          title="请选择图谱切片"
          description="从全景进入领域，或使用岗位直达入口。"
        />
      )}
      {graph.loading && (
        <ResourceFeedback tone="loading">正在读取实时图谱结构……</ResourceFeedback>
      )}
      {graph.failed && (
        <GraphApiErrorNotice
          error={graph.query.error}
          classifyOptions={{ resource: base.graphSource === 'job' ? '岗位图谱' : '领域图谱' }}
          onRetry={() => { void graph.query.refetch() }}
        />
      )}
      <GraphSnapshotResult controller={controller} />
    </>
  )
}

export function GraphExplorerGraphPanel({
  controller,
}: { controller: GraphExplorerController }) {
  return (
    <section className="graph-explorer__graph" aria-labelledby="graph-live-heading">
      <GraphPanelHeader controller={controller} />
      <GraphResult controller={controller} />
    </section>
  )
}
