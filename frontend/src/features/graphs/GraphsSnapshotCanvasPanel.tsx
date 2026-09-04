import {
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
} from 'lucide-react'

import type { GraphHops } from '../../components/navigation/graphRouteQuery'
import { useUiLanguage } from '../../i18n/uiLanguage'
import { GraphCanvas } from './GraphCanvas'
import type { GraphsPageController } from './useGraphsPageController'

export function GraphsSnapshotCanvasPanel({
  controller,
}: { controller: GraphsPageController }) {
  const { text } = useUiLanguage()
  const { panel, props, snapshot } = controller
  const {
    collapseGraphCanvas,
    graphViewerTitleRef,
    isCanvasStageOpen,
    isGraphPanelVisible,
    toggleGraphCanvasVisibility,
    toggleGraphPanelVisibility,
  } = panel
  if (!isCanvasStageOpen || snapshot.state.status !== 'success') return null
  const data = snapshot.state.data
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
              aria-label={text('收起图谱栏', 'Collapse graph panel')}
              title={`${text('收起', 'Collapse')} ${text('图谱栏', 'graph panel')} (Ctrl+Alt+G)`}
            >
              <PanelRightClose size={15} aria-hidden="true" />
            </button>
          </div>
        </div>
      </header>
      <div className="graphs-split__canvas-body graphs-immersive-canvas__body">
        <GraphCanvas
          key={`${data.snapshot_id}:${data.created_at}:${data.nodes.length}:${data.edges.length}`}
          snapshot={data}
          allowDisclosureModeSwitch
          allowColorModeSwitch
          colorMode={props.graphColor === 'kind'
            ? 'kind' : props.graphColor === 'level' ? 'level' : 'technology'}
          viewMode={props.graphView}
          hops={props.graphHops}
          searchQuery={props.graphSearch}
          pivotBusinessId={props.graphPivot ?? props.graphField ?? props.graphJobId ?? props.graphSkillId}
          selectedBusinessId={props.graphSelection}
          kindFilters={props.graphKinds}
          relationFilters={props.graphRelations}
          categoryFilters={props.graphCategories}
          levelFilters={props.graphLevels}
          onViewModeChange={props.onGraphViewChange}
          onColorModeChange={(mode) => props.onGraphColorChange?.(
            mode === 'kind' ? 'kind' : mode === 'level' ? 'level' : 'tech',
          )}
          onHopsChange={(hops) => props.onGraphHopsChange?.(hops as GraphHops)}
          onSearchQueryChange={props.onGraphSearchChange}
          onPivotBusinessIdChange={props.onGraphPivotChange}
          onSelectedBusinessIdChange={props.onGraphSelectionChange}
          onFocusBusinessIdsChange={props.onGraphFocusChange}
          onFiltersChange={props.onGraphFiltersChange}
          immersiveHint={text('按 Esc 收起图谱栏。', 'Press Esc to collapse the graph panel.')}
          onDrillDownNode={controller.handleCanvasDrillDown}
        />
      </div>
    </section>
  )
}
