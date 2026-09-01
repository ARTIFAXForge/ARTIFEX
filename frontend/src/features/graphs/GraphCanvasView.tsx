import type { KeyboardEvent as ReactKeyboardEvent } from 'react'

import {
  GraphFilterDock,
  GraphLegend,
  GraphPivotBar,
  GraphStage,
  GraphTableView,
  GraphToolbar,
  type GraphDisclosureMode,
} from '../../components/graph/ui'
import { buildGraphAxisLegend } from './graphAxis'
import { buildFilterDockModel } from './graphFilterGroups'
import { getGraphRelationLabel } from './graphModel'
import { GraphCanvasInspectors } from './GraphCanvasInspectors'
import type { GraphCanvasProps } from './GraphCanvas'
import type { useGraphCanvasController } from './useGraphCanvasController'
import { useUiLanguage } from '../../i18n/uiLanguage'
import {
  graphJobLevelLabel,
  graphRelationLabel,
  graphSkillCategoryLabel,
} from './graphI18n'

const hopOptions = [1, 2, 3] as const

type Controller = ReturnType<typeof useGraphCanvasController>

type GraphCanvasViewProps = {
  controller: Controller
  allowColorModeSwitch: GraphCanvasProps['allowColorModeSwitch']
  allowDisclosureModeSwitch: GraphCanvasProps['allowDisclosureModeSwitch']
  immersiveHint: GraphCanvasProps['immersiveHint']
  onDrillDownNode: GraphCanvasProps['onDrillDownNode']
}

function getLayoutContext(controller: Controller) {
  const { layout } = controller
  const pivotNode = layout.activePivotId === null
    ? null
    : layout.nodeById.get(layout.activePivotId) ?? null
  return {
    ego: layout.ego,
    filtered: layout.filtered,
    pivotNode,
    progressiveGraph: layout.progressiveGraph,
  }
}

function GraphCanvasToolbar({
  allowColorModeSwitch,
  allowDisclosureModeSwitch,
  controller,
}: Omit<GraphCanvasViewProps, 'immersiveHint' | 'onDrillDownNode'>) {
  const { text } = useUiLanguage()
  const { controls, display, engine, interaction, layout, model } = controller
  const { ego, filtered, pivotNode, progressiveGraph } = getLayoutContext(controller)

  function changeDisclosureMode(next: GraphDisclosureMode): void {
    if (next === display.disclosureMode) return
    display.setDisclosureMode(next)
    interaction.resetDisclosure()
  }

  function locateFirstSearchResult(): void {
    const query = interaction.filters.search.trim().toLocaleLowerCase('zh-CN')
    if (query === '') return
    const match = model.nodes.find((node) => node.searchText.includes(query))
    if (match === undefined) {
      interaction.announce(text('没有匹配的节点。', 'No matching nodes.'))
      return
    }
    interaction.selectNode(match.id)
    engine.focusNode(match.id)
  }

  return (
    <>
      <GraphToolbar
        summary={{
          nodeCount: layout.visibleNodes.length,
          edgeCount: layout.visibleEdges.length,
          hiddenByFilter: model.nodes.length - filtered.nodes.length,
          outsideHops: ego === null ? 0 : filtered.nodes.length - layout.visibleNodes.length,
          awaitingExpansion: progressiveGraph?.hiddenNodeCount ?? 0,
          maxHops: interaction.maxHops,
          isProgressive: display.isProgressive,
          showHint: pivotNode === null,
        }}
        disclosure={allowDisclosureModeSwitch
          ? { value: display.disclosureMode, onChange: changeDisclosureMode }
          : null}
        colorAxis={allowColorModeSwitch && display.effectiveColorMode !== 'kind'
          ? {
              value: display.effectiveColorMode,
              onChange: (next) => {
                display.setSelectedColorMode(next)
                controls.onColorModeChange?.(next)
              },
            }
          : null}
        search={{
          value: interaction.filters.search,
          onChange: (value) => {
            interaction.changeFilters({ ...interaction.filters, search: value })
            controls.onSearchQueryChange?.(value)
          },
          onLocate: locateFirstSearchResult,
        }}
        view={{
          value: display.effectiveView,
          onChange: (next) => {
            display.setView(next)
            controls.onViewModeChange?.(next)
          },
        }}
        zoom={{
          store: engine.viewport,
          onZoomIn: () => engine.zoomStep(1),
          onZoomOut: () => engine.zoomStep(-1),
          onReset: () => {
            engine.reset()
            if (display.isProgressive) interaction.clearSelection()
          },
        }}
        layout={{
          onFit: () => engine.fit(),
          isPaused: display.isSimulationPaused,
          onTogglePause: () => display.setIsSimulationPaused((paused) => !paused),
          showAllLabels: display.showAllLabels,
          onToggleLabels: () => display.setShowAllLabels((current) => !current),
        }}
      />
      {display.effectiveView === 'graph' && pivotNode !== null && (
        <GraphPivotBar
          label={pivotNode.label}
          isProgressive={display.isProgressive}
          maxHops={interaction.maxHops}
          hopOptions={hopOptions}
          onClear={interaction.clearSelection}
          onChangeHops={(next) => {
            interaction.setMaxHops(next)
            controls.onHopsChange?.(next)
          }}
        />
      )}
    </>
  )
}

function getStageLabel(controller: Controller, english: boolean): string {
  const { display, layout } = controller
  const { pivotNode, progressiveGraph } = getLayoutContext(controller)
  if (display.isProgressive) {
    if (english) {
      return `Progressive graph with ${layout.visibleNodes.length} nodes and ${layout.visibleEdges.length} relations; `
        + `${progressiveGraph?.hiddenNodeCount ?? 0} nodes remain collapsed. Switch to the table for complete data.`
    }
    return `分层展开图，${layout.visibleNodes.length} 个节点、${layout.visibleEdges.length} 条关系，`
      + `尚有 ${progressiveGraph?.hiddenNodeCount ?? 0} 个节点未展开。完整数据可切换到表格视图。`
  }
  if (pivotNode !== null) {
    if (english) {
      return `Star graph pivoted on ${pivotNode.label}, with ${layout.visibleNodes.length} nodes and `
        + `${layout.visibleEdges.length} relations. Switch to the table for complete data.`
    }
    return `以 ${pivotNode.label} 为支点的星状关系图，${layout.visibleNodes.length} 个节点、`
      + `${layout.visibleEdges.length} 条关系。完整数据可切换到表格视图。`
  }
  if (english) {
    return `Graph overview with ${layout.visibleNodes.length} nodes and ${layout.visibleEdges.length} relations. Switch to the table for complete data.`
  }
  return `图谱总览，${layout.visibleNodes.length} 个节点、${layout.visibleEdges.length} 条关系。`
    + '完整数据可切换到表格视图。'
}

function hiddenChildCount(controller: Controller, nodeId: string): number {
  return controller.layout.progressiveGraph?.hiddenChildCountByNodeId.get(nodeId) ?? 0
}

function GraphPlot({
  allowColorModeSwitch,
  controller,
  immersiveHint,
}: Pick<GraphCanvasViewProps, 'allowColorModeSwitch' | 'controller' | 'immersiveHint'>) {
  const { english, text } = useUiLanguage()
  const { display, engine, interaction, layout, model, scene, stageNodes } = controller
  const { ego, filtered } = getLayoutContext(controller)
  const legendItems = !allowColorModeSwitch || display.effectiveColorMode === 'kind'
    ? []
    : buildGraphAxisLegend(model, display.effectiveColorMode).map((item) => ({
      ...item,
      label: display.effectiveColorMode === 'technology'
        ? graphSkillCategoryLabel(item.key, item.label, english)
        : graphJobLevelLabel(item.key, item.label, english),
    }))

  if (display.effectiveView === 'table') {
    return (
      <GraphTableView
        edges={filtered.edges}
        nodeById={layout.nodeById}
        relationLabel={(type) => english ? graphRelationLabel(type, true) : getGraphRelationLabel(type)}
        onSelectEdge={interaction.selectEdge}
      />
    )
  }
  if (stageNodes.length === 0) {
    return <p className="graph-canvas__empty">{text('当前筛选条件下没有可显示的节点。', 'No nodes match the current filters.')}</p>
  }

  return (
    <>
      <GraphStage
        engine={engine}
        nodes={stageNodes}
        edges={layout.visibleEdges}
        selection={scene.selection}
        emphasis={scene.emphasis}
        filters={scene.filters}
        showAllLabels={display.showAllLabels}
        label={getStageLabel(controller, english)}
        roleDescription={text('关系图谱', 'relationship graph')}
        keyboardFocusId={scene.keyboardFocusId}
        describeNode={scene.describeNode}
        onFocusNodeChange={interaction.setKeyboardNodeId}
        onSelectNode={interaction.selectNode}
        onActivateNode={interaction.openDetail}
        onTogglePivot={(nodeId) => interaction.togglePivot(
          nodeId,
          hiddenChildCount(controller, nodeId) > 0 || interaction.expandedNodeIds.has(nodeId),
        )}
        onClearSelection={() => {
          interaction.clearSelection()
          interaction.announce(text('已清除选中。', 'Selection cleared.'))
        }}
        onAnnounce={interaction.announce}
        onEscape={interaction.handleEscape}
      />
      <p className="graph-canvas__hint">
        {display.isProgressive
          ? text('单击节点看详情，双击或按空格逐层展开，再次操作即可折叠；拖动节点调整位置，滚轮或双指缩放、拖拽空白处平移，方向键在相邻节点间移动。', 'Select a node for details. Double-click or press Space to expand or collapse a level. Drag nodes, zoom with the wheel or pinch, pan empty space, and use arrow keys between neighbors.')
          : text(`单击节点看详情，点击空白清除选中；拖动节点调整位置，双击设为支点；滚轮或双指缩放、拖拽空白处平移，方向键在相邻节点间移动${ego === null ? '' : '，只有支点与第一跳显示名称'}。`, `Select a node for details or empty space to clear selection. Drag nodes, double-click to set a pivot, zoom and pan, and use arrow keys between neighbors${ego === null ? '' : '; only the pivot and first hop show labels'}.`)}
        {immersiveHint === undefined ? '' : ` ${immersiveHint}`}
      </p>
      {legendItems.length > 0 && (
        <GraphLegend
          title={display.effectiveColorMode === 'technology' ? text('技术栈图例', 'Technology legend') : text('岗位级别图例', 'Job-level legend')}
          items={legendItems}
        />
      )}
    </>
  )
}

function GraphCanvasBody({
  allowColorModeSwitch,
  controller,
  immersiveHint,
  onDrillDownNode,
}: Pick<
  GraphCanvasViewProps,
  'allowColorModeSwitch' | 'controller' | 'immersiveHint' | 'onDrillDownNode'
>) {
  const { display, engine, inspectorRef, interaction, layout, model, modelNodeById } = controller
  const detailNode = interaction.detailId === null
    ? null
    : modelNodeById.get(interaction.detailId) ?? null
  const detailEdge = interaction.selectedEdgeId === null
    ? null
    : model.edges.find((edge) => edge.id === interaction.selectedEdgeId) ?? null
  const stageClassName = `graph-canvas__stage${display.effectiveView === 'graph' ? ' is-graph' : ' is-table'}`
    + `${display.isProgressive && display.effectiveView === 'graph' ? ' is-progressive' : ''}`
    + `${detailNode !== null || detailEdge !== null ? ' has-inspector' : ''}`

  return (
    <div className={stageClassName}>
      <div className="graph-canvas__plot">
        <GraphPlot
          allowColorModeSwitch={allowColorModeSwitch}
          controller={controller}
          immersiveHint={immersiveHint}
        />
      </div>
      <GraphCanvasInspectors
        model={model}
        nodeById={modelNodeById}
        detailNode={detailNode}
        detailEdge={detailEdge}
        isProgressive={display.isProgressive}
        activePivotId={layout.activePivotId}
        hiddenChildCount={detailNode === null ? 0 : hiddenChildCount(controller, detailNode.id)}
        interaction={interaction}
        engine={engine}
        onDrillDownNode={onDrillDownNode}
        panelRef={inspectorRef}
      />
    </div>
  )
}

export function GraphCanvasView({ controller, ...props }: GraphCanvasViewProps) {
  const { english, text } = useUiLanguage()
  const { interaction, model } = controller
  const dock = buildFilterDockModel(model, interaction.filters, interaction.changeFilters, english)

  function handleRootKeyDown(event: ReactKeyboardEvent<HTMLElement>): void {
    if (event.key !== 'Escape' || event.defaultPrevented) return
    if (!interaction.handleEscape()) return
    event.preventDefault()
    event.stopPropagation()
  }

  return (
    <section className="graph-canvas" aria-label={text('图谱画布', 'Graph canvas')} onKeyDown={handleRootKeyDown}>
      <GraphCanvasToolbar controller={controller} {...props} />
      <GraphFilterDock
        groups={dock.groups}
        activeMenu={interaction.activeFilterMenu}
        onActiveMenuChange={interaction.setActiveFilterMenu}
        onReset={dock.hasCustomFilters ? interaction.resetFilters : null}
      />
      {model.danglingEdgeCount > 0 && (
        <p className="graph-canvas__warning" role="status">
          {text(`有 ${model.danglingEdgeCount} 条关系缺少必要信息，暂未显示。`, `${model.danglingEdgeCount} relations are hidden because required data is missing.`)}
        </p>
      )}
      <GraphCanvasBody controller={controller} {...props} />
      <p className="graph-canvas__live" role="status" aria-live="polite" aria-label={text('图谱状态播报', 'Graph status announcements')}>
        {interaction.announcement}
      </p>
    </section>
  )
}
