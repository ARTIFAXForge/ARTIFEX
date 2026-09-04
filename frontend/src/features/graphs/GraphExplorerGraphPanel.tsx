import {
  ResourceEmpty,
  ResourceFeedback,
} from '../../components/workspace/ResourceWorkspace'
import { GraphApiErrorNotice } from './GraphApiErrorNotice'
import { GraphCanvas } from './GraphCanvas'
import type { GraphExplorerController } from './useGraphExplorerController'
import { useUiLanguage } from '../../i18n/uiLanguage'
import { graphJobLevelLabel, graphSkillCategoryLabel } from './graphI18n'

function GraphPanelHeader({ controller }: { controller: GraphExplorerController }) {
  const { locale, text } = useUiLanguage()
  const { activeView, base, graph, setActiveView } = controller
  return (
    <header className="graph-explorer__graph-heading">
      <div>
        <span className="graph-explorer__eyebrow">
          {base.graphSource === 'job'
            ? 'Job projection'
            : base.graphSource === 'skill' ? 'Skill projection' : 'Field projection'}
        </span>
        <h3 id="graph-live-heading">
          {base.graphSource === 'job'
            ? graph.resolvedJobName
            : base.graphSource === 'skill' ? graph.resolvedSkillName : graph.resolvedFieldName}
        </h3>
      </div>
      {graph.snapshot !== null && (
        <div className="graph-explorer__canvas-dock">
          <div className="graph-explorer__view-switch" role="group" aria-label={text('图谱颜色维度', 'Graph color dimension')}>
            <button
              type="button"
              aria-pressed={activeView === 'technology'}
              className={activeView === 'technology' ? 'is-active' : undefined}
              onClick={() => setActiveView('technology')}
            >
              {text('按技术栈', 'Technology')}
            </button>
            <button
              type="button"
              aria-pressed={activeView === 'level'}
              className={activeView === 'level' ? 'is-active' : undefined}
              onClick={() => setActiveView('level')}
            >
              {text('按级别', 'Level')}
            </button>
          </div>
          <span
            className="graph-explorer__canvas-stats"
            aria-live="polite"
            title={text('画布筛选后的实时数量见画布工具条的「当前显示」。', 'See Current view in the canvas toolbar for live filtered counts.')}
          >
            {text('切片共', 'Slice:')} {graph.model?.nodes.length.toLocaleString(locale) ?? 0} {text('个节点', 'nodes')} · {graph.model?.edges.length.toLocaleString(locale) ?? 0} {text('条关系', 'relations')}
          </span>
        </div>
      )}
    </header>
  )
}

function GraphLegend({ controller }: { controller: GraphExplorerController }) {
  const { english, text } = useUiLanguage()
  const { activeView, graph } = controller
  return (
    <details
      className="graph-explorer__legend"
      aria-label={activeView === 'technology' ? text('技术栈图例', 'Technology legend') : text('岗位级别图例', 'Job-level legend')}
      open={graph.legend.length <= 4}
    >
      <summary>
        <span className="graph-explorer__legend-title">
          {activeView === 'technology' ? text('技术栈图例', 'Technology legend') : text('岗位级别图例', 'Job-level legend')}
        </span>
        <span className="graph-explorer__legend-scope">{text('切片全量', 'Full slice')}</span>
      </summary>
      <div className="graph-explorer__legend-list">
        {graph.legend.length > 0
          ? graph.legend.map((item) => (
            <span key={item.key} className="graph-explorer__legend-item">
              <span
                className={`graph-explorer__legend-swatch graph-explorer__legend-swatch--${item.tokenIndex}`}
                aria-hidden="true"
              />
              {activeView === 'technology'
                ? graphSkillCategoryLabel(item.key, item.label, english)
                : graphJobLevelLabel(item.key, item.label, english)} <small>{item.count}</small>
            </span>
          ))
          : (
            <span className="graph-explorer__legend-empty">
              {text('当前图谱没有可用于该维度的节点', 'No nodes are available for this dimension.')}
            </span>
          )}
      </div>
      <p className="graph-explorer__legend-note">
        {text('计数按整片切片统计；画布筛选生效后的数量以工具条的「当前显示」为准。', 'Counts cover the full slice. Use Current view in the toolbar for filtered canvas counts.')}
      </p>
    </details>
  )
}

function GraphSnapshotResult({ controller }: { controller: GraphExplorerController }) {
  const { actions, activeView, base, graph } = controller
  const props = controller.props ?? ({} as GraphExplorerController['props'])
  if (graph.snapshot === null) return null

  return (
    <div className="graph-explorer__canvas-frame">
      <div className="graph-explorer__canvas">
        <GraphCanvas
          key={graph.snapshot.snapshot_id}
          snapshot={graph.snapshot}
          colorMode={props.colorMode === 'kind' ? 'kind' : activeView}
          viewMode={props.viewMode}
          hops={props.hops}
          searchQuery={props.searchQuery}
          pivotBusinessId={props.pivotBusinessId}
          selectedBusinessId={props.selectedBusinessId}
          kindFilters={props.kindFilters}
          relationFilters={props.relationFilters}
          categoryFilters={props.categoryFilters}
          levelFilters={props.levelFilters}
          onViewModeChange={props.onViewModeChange}
          onHopsChange={props.onHopsChange}
          onSearchQueryChange={props.onSearchQueryChange}
          onPivotBusinessIdChange={props.onPivotBusinessIdChange}
          onSelectedBusinessIdChange={props.onSelectedBusinessIdChange}
          onFocusBusinessIdsChange={props.onFocusBusinessIdsChange}
          onFiltersChange={props.onFiltersChange}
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
  const { text } = useUiLanguage()
  const { base, graph } = controller
  const hasSelection = base.selectedFieldCode !== ''
    || base.selectedJobId !== ''
    || base.selectedSkillId !== ''

  return (
    <>
      {!hasSelection && (
        <ResourceEmpty
          headingLevel={4}
          title={text('请选择图谱切片', 'Select a graph slice')}
          description={text('从全景进入领域，或使用岗位直达入口。', 'Open a field from the panorama or use the direct job search.')}
        />
      )}
      {graph.loading && (
        <ResourceFeedback tone="loading">{text('正在读取实时图谱结构……', 'Loading live graph structure…')}</ResourceFeedback>
      )}
      {graph.failed && (
        <GraphApiErrorNotice
          error={graph.query.error}
          classifyOptions={{
            resource: base.graphSource === 'job'
              ? text('岗位图谱', 'job graph')
              : base.graphSource === 'skill'
                ? text('技能图谱', 'skill graph')
                : text('领域图谱', 'field graph'),
          }}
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
