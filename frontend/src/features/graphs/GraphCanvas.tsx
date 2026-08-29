import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
} from 'react'

import {
  GraphFilterDock,
  GraphLegend,
  GraphPivotBar,
  GraphStage,
  GraphTableView,
  GraphToolbar,
  createGraphStageEngine,
  type GraphDisclosureMode,
  type GraphViewMode,
} from '../../components/graph/ui'
import {
  buildGraphModel,
  getGraphRelationLabel,
  type GraphViewEdge,
  type GraphViewNode,
} from './graphModel'
import {
  buildGraphAxisLegend,
  graphAxisValues,
  type GraphExplorerView,
} from './graphAxis'
import { buildFilterDockModel } from './graphFilterGroups'
import { buildStageNodes } from './graphStageNodes'
import { stepGraphSimulation, type SimulationNode } from './graphSimulation'
import { GraphCanvasInspectors } from './GraphCanvasInspectors'
import { useGraphInteraction } from './useGraphInteraction'
import { useGraphSceneInput } from './useGraphSceneInput'
import {
  layoutCanvasHeight,
  layoutCanvasWidth,
  useGraphLayout,
} from './useGraphLayout'
import type { GraphSnapshotExport } from './types'
import './GraphCanvas.css'

const hopOptions = [1, 2, 3] as const

export type GraphCanvasProps = {
  snapshot: GraphSnapshotExport
  colorMode?: GraphExplorerView | 'kind'
  /** 外部下钻列表请求画布定位并高亮的节点；不自动打开详情面板。 */
  focusNodeId?: string | null
  progressiveDisclosure?: boolean
  allowDisclosureModeSwitch?: boolean
  allowColorModeSwitch?: boolean
  /** 仅由沉浸式承载层补充的操作提示，避免在实时下钻页误报退出快捷键。 */
  immersiveHint?: string
  onActiveNodeChange?: (node: GraphViewNode | null) => void
  /** 返回 true 表示宿主已接管路由；否则保留链接自身的可导航 href。 */
  onDrillDownNode?: (node: GraphViewNode) => boolean | void
}

/**
 * 快照图谱画布。
 *
 * 渲染与命中全部走 `src/components/graph` 的内核：buildScene 出绘制清单、
 * Canvas2DRenderer 画、hitTest 命中，三者共用同一份半径定义。此前这里另有一层
 * 被 CSS 压成 1px、`pointer-events: none` 的 SVG 承载键盘语义，现已删除 ——
 * 无障碍改由 `role="application"` 容器 + 空间方向键 + 表格替代路径承担。
 *
 * 本文件只做编排：状态机在 useGraphInteraction，派生布局在 useGraphLayout，
 * 绘制在引擎里，界面块在 components/graph/ui。
 */
export function GraphCanvas({
  snapshot,
  colorMode = 'kind',
  focusNodeId = null,
  progressiveDisclosure = false,
  allowDisclosureModeSwitch = false,
  allowColorModeSwitch = false,
  immersiveHint,
  onActiveNodeChange,
  onDrillDownNode,
}: GraphCanvasProps): ReactNode {
  const model = useMemo(() => buildGraphModel(snapshot), [snapshot])
  const modelNodeById = useMemo(
    () => new Map(model.nodes.map((node) => [node.id, node])),
    [model.nodes],
  )
  const [disclosureMode, setDisclosureMode] = useState<GraphDisclosureMode>(
    progressiveDisclosure ? 'progressive' : 'overview',
  )
  const [selectedColorMode, setSelectedColorMode] = useState<GraphExplorerView>(
    colorMode === 'kind' ? 'technology' : colorMode,
  )
  const [view, setView] = useState<GraphViewMode>('graph')
  const [showAllLabels, setShowAllLabels] = useState(false)
  const [isSimulationPaused, setIsSimulationPaused] = useState(false)
  const inspectorRef = useRef<HTMLElement>(null)

  const isProgressive = allowDisclosureModeSwitch
    ? disclosureMode === 'progressive'
    : progressiveDisclosure
  const effectiveColorMode = allowColorModeSwitch ? selectedColorMode : colorMode

  const engine = useMemo(() => createGraphStageEngine({
    // 引擎回传当前帧的边，所以这个回调是纯的：不读任何 ref。
    // SceneEdgeInput 是 GraphViewEdge 的结构子集，力导向只用 source/target/relType。
    step: (nodes, edges, alpha, pinnedNodeId) => {
      stepGraphSimulation(
        nodes as unknown as SimulationNode[],
        edges as unknown as readonly GraphViewEdge[],
        alpha,
        pinnedNodeId,
      )
    },
  }), [])
  useEffect(() => () => engine.dispose(), [engine])

  const interaction = useGraphInteraction({
    model,
    nodeById: modelNodeById,
    engine,
    isProgressive,
    onActiveNodeChange,
  })
  const layout = useGraphLayout({
    model,
    filters: interaction.filters,
    pivotId: interaction.pivotId,
    expandedNodeIds: interaction.expandedNodeIds,
    maxHops: interaction.maxHops,
    isProgressive,
  })
  const { activePivotId, ego, filtered, nodeById, progressiveGraph } = layout

  const axisValues = useMemo(
    () => (effectiveColorMode === 'kind'
      ? []
      : graphAxisValues(model.nodes, effectiveColorMode)),
    [effectiveColorMode, model.nodes],
  )
  const stageNodes = useMemo(() => buildStageNodes({
    nodes: layout.visibleNodes,
    edges: layout.visibleEdges,
    positions: layout.basePositions,
    width: layoutCanvasWidth,
    height: layoutCanvasHeight,
    colorMode: effectiveColorMode,
    axisValues,
  }), [
    axisValues,
    effectiveColorMode,
    layout.basePositions,
    layout.visibleEdges,
    layout.visibleNodes,
  ])
  useEffect(() => {
    engine.warm(0.9)
  }, [engine, stageNodes])
  const prefersReducedMotion = useMemo(() => (
    typeof window !== 'undefined'
      && typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  ), [])
  useEffect(() => {
    engine.setSimulationEnabled(!isSimulationPaused && !prefersReducedMotion)
  }, [engine, isSimulationPaused, prefersReducedMotion])
  useEffect(() => {
    if (interaction.detailId !== null || interaction.selectedEdgeId !== null) {
      inspectorRef.current?.focus()
    }
  }, [interaction.detailId, interaction.selectedEdgeId])

  /*
   * 外部下钻请求：用 React 官方的「渲染期按 props 调整 state」写法，
   * 而不是在 effect 里 setState —— 后者要多跑一轮渲染，本仓的 lint 也禁止。
   * 真正的副作用（移动视口）留在下面的 effect 里。
   */
  const [appliedFocusId, setAppliedFocusId] = useState<string | null>(null)
  const externalFocusId = focusNodeId === '' ? null : focusNodeId
  if (
    externalFocusId !== appliedFocusId
    && (externalFocusId === null
      || stageNodes.some((node) => node.id === externalFocusId))
  ) {
    setAppliedFocusId(externalFocusId)
    if (externalFocusId !== null) interaction.focusExternal(externalFocusId)
  }
  useEffect(() => {
    if (appliedFocusId === null) return
    engine.focusNode(appliedFocusId)
  }, [appliedFocusId, engine])

  const scene = useGraphSceneInput({
    stageNodes,
    filteredNodes: filtered.nodes,
    nodeById: modelNodeById,
    search: interaction.filters.search,
    selectedNodeId: interaction.selectedNodeId,
    selectedEdgeId: interaction.selectedEdgeId,
    keyboardNodeId: interaction.keyboardNodeId,
    activePivotId,
    expandableNodeIds: layout.expandableNodeIds,
    expandedNodeIds: interaction.expandedNodeIds,
    ego,
    colorMode: effectiveColorMode,
    isProgressive,
  })

  const dock = buildFilterDockModel(model, interaction.filters, interaction.changeFilters)
  const detailNode = interaction.detailId === null
    ? null
    : modelNodeById.get(interaction.detailId) ?? null
  const detailEdge = interaction.selectedEdgeId === null
    ? null
    : model.edges.find((edge) => edge.id === interaction.selectedEdgeId) ?? null
  const pivotNode = activePivotId === null ? null : nodeById.get(activePivotId) ?? null
  const hiddenChildCount = (nodeId: string): number => (
    progressiveGraph?.hiddenChildCountByNodeId.get(nodeId) ?? 0
  )

  /* 分级冒泡：只有真的关掉一层才拦下 Escape，否则放行给宿主的「Esc 关闭图谱」。 */
  function handleRootKeyDown(event: ReactKeyboardEvent<HTMLElement>): void {
    if (event.key !== 'Escape' || event.defaultPrevented) return
    if (!interaction.handleEscape()) return
    event.preventDefault()
    event.stopPropagation()
  }

  function changeDisclosureMode(next: GraphDisclosureMode): void {
    if (next === disclosureMode) return
    setDisclosureMode(next)
    interaction.resetDisclosure()
  }

  function locateFirstSearchResult(): void {
    const query = interaction.filters.search.trim().toLocaleLowerCase('zh-CN')
    if (query === '') return
    const match = model.nodes.find((node) => node.searchText.includes(query))
    if (match === undefined) {
      interaction.announce('没有匹配的节点。')
      return
    }
    interaction.selectNode(match.id)
    engine.focusNode(match.id)
  }

  const stageLabel = isProgressive
    ? `分层展开图，${layout.visibleNodes.length} 个节点、${layout.visibleEdges.length} 条关系，`
      + `尚有 ${progressiveGraph?.hiddenNodeCount ?? 0} 个节点未展开。完整数据可切换到表格视图。`
    : pivotNode !== null
      ? `以 ${pivotNode.label} 为支点的星状关系图，${layout.visibleNodes.length} 个节点、`
        + `${layout.visibleEdges.length} 条关系。完整数据可切换到表格视图。`
      : `图谱总览，${layout.visibleNodes.length} 个节点、${layout.visibleEdges.length} 条关系。`
        + '完整数据可切换到表格视图。'
  const legendItems = allowColorModeSwitch && effectiveColorMode !== 'kind'
    ? buildGraphAxisLegend(model, effectiveColorMode)
    : []

  return (
    <section
      className="graph-canvas"
      aria-label="图谱画布"
      onKeyDown={handleRootKeyDown}
    >
      <GraphToolbar
        summary={{
          nodeCount: layout.visibleNodes.length,
          edgeCount: layout.visibleEdges.length,
          hiddenByFilter: model.nodes.length - filtered.nodes.length,
          outsideHops: ego === null
            ? 0
            : filtered.nodes.length - layout.visibleNodes.length,
          awaitingExpansion: progressiveGraph?.hiddenNodeCount ?? 0,
          maxHops: interaction.maxHops,
          isProgressive,
          showHint: pivotNode === null,
        }}
        disclosure={allowDisclosureModeSwitch
          ? { value: disclosureMode, onChange: changeDisclosureMode }
          : null}
        colorAxis={allowColorModeSwitch && effectiveColorMode !== 'kind'
          ? { value: effectiveColorMode, onChange: setSelectedColorMode }
          : null}
        search={{
          value: interaction.filters.search,
          onChange: (value) => interaction.changeFilters({
            ...interaction.filters,
            search: value,
          }),
          onLocate: locateFirstSearchResult,
        }}
        view={{ value: view, onChange: setView }}
        zoom={{
          store: engine.viewport,
          onZoomIn: () => engine.zoomStep(1),
          onZoomOut: () => engine.zoomStep(-1),
          onReset: () => {
            engine.reset()
            if (isProgressive) interaction.clearSelection()
          },
        }}
        layout={{
          onFit: () => engine.fit(),
          isPaused: isSimulationPaused,
          onTogglePause: () => setIsSimulationPaused((paused) => !paused),
          showAllLabels,
          onToggleLabels: () => setShowAllLabels((current) => !current),
        }}
      />

      {view === 'graph' && pivotNode !== null && (
        <GraphPivotBar
          label={pivotNode.label}
          isProgressive={isProgressive}
          maxHops={interaction.maxHops}
          hopOptions={hopOptions}
          onClear={interaction.clearSelection}
          onChangeHops={interaction.setMaxHops}
        />
      )}

      <GraphFilterDock
        groups={dock.groups}
        activeMenu={interaction.activeFilterMenu}
        onActiveMenuChange={interaction.setActiveFilterMenu}
        onReset={dock.hasCustomFilters ? interaction.resetFilters : null}
      />

      {model.danglingEdgeCount > 0 && (
        <p className="graph-canvas__warning" role="status">
          有 {model.danglingEdgeCount} 条关系缺少必要信息，暂未显示。
        </p>
      )}

      <div
        className={`graph-canvas__stage${view === 'graph' ? ' is-graph' : ' is-table'}`
          + `${isProgressive && view === 'graph' ? ' is-progressive' : ''}`
          + `${detailNode !== null || detailEdge !== null ? ' has-inspector' : ''}`}
      >
        <div className="graph-canvas__plot">
          {view === 'graph' ? (
            stageNodes.length === 0 ? (
              <p className="graph-canvas__empty">当前筛选条件下没有可显示的节点。</p>
            ) : (
              <GraphStage
                engine={engine}
                nodes={stageNodes}
                edges={layout.visibleEdges}
                selection={scene.selection}
                emphasis={scene.emphasis}
                filters={scene.filters}
                showAllLabels={showAllLabels}
                label={stageLabel}
                roleDescription="关系图谱"
                keyboardFocusId={scene.keyboardFocusId}
                describeNode={scene.describeNode}
                onFocusNodeChange={interaction.setKeyboardNodeId}
                onSelectNode={interaction.selectNode}
                onActivateNode={interaction.openDetail}
                onTogglePivot={(nodeId) => interaction.togglePivot(
                  nodeId,
                  hiddenChildCount(nodeId) > 0
                    || interaction.expandedNodeIds.has(nodeId),
                )}
                onClearSelection={() => {
                  interaction.clearSelection()
                  interaction.announce('已清除选中。')
                }}
                onAnnounce={interaction.announce}
                onEscape={interaction.handleEscape}
              />
            )
          ) : (
            <GraphTableView
              edges={filtered.edges}
              nodeById={nodeById}
              relationLabel={getGraphRelationLabel}
              onSelectEdge={interaction.selectEdge}
            />
          )}

          {view === 'graph' && stageNodes.length > 0 && (
            <p className="graph-canvas__hint">
              {isProgressive
                ? '单击节点看详情，双击或按空格逐层展开，再次操作即可折叠；拖动节点调整位置，滚轮或双指缩放、拖拽空白处平移，方向键在相邻节点间移动。'
                : `单击节点看详情，点击空白清除选中；拖动节点调整位置，双击设为支点；滚轮或双指缩放、拖拽空白处平移，方向键在相邻节点间移动${ego === null ? '' : '，只有支点与第一跳显示名称'}。`}
              {immersiveHint === undefined ? '' : ` ${immersiveHint}`}
            </p>
          )}

          {legendItems.length > 0 && view === 'graph' && (
            <GraphLegend
              title={effectiveColorMode === 'technology' ? '技术栈图例' : '岗位级别图例'}
              items={legendItems}
            />
          )}
        </div>

        <GraphCanvasInspectors
          model={model}
          nodeById={modelNodeById}
          detailNode={detailNode}
          detailEdge={detailEdge}
          isProgressive={isProgressive}
          activePivotId={activePivotId}
          hiddenChildCount={detailNode === null ? 0 : hiddenChildCount(detailNode.id)}
          interaction={interaction}
          engine={engine}
          onDrillDownNode={onDrillDownNode}
          panelRef={inspectorRef}
        />
      </div>

      <p
        className="graph-canvas__live"
        role="status"
        aria-live="polite"
        aria-label="图谱状态播报"
      >
        {interaction.announcement}
      </p>
    </section>
  )
}
