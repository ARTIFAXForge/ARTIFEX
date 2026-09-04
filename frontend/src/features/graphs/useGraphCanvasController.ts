import { useEffect, useMemo, useRef, useState } from 'react'

import {
  createGraphStageEngine,
  type GraphDisclosureMode,
  type GraphViewMode,
} from '../../components/graph/ui'
import { buildGraphModel, type GraphViewEdge } from './graphModel'
import { graphAxisValues, type GraphExplorerView } from './graphAxis'
import { buildStageNodes } from './graphStageNodes'
import { stepGraphSimulation, type SimulationNode } from './graphSimulation'
import { useGraphInteraction } from './useGraphInteraction'
import { useGraphSceneInput } from './useGraphSceneInput'
import {
  layoutCanvasHeight,
  layoutCanvasWidth,
  useGraphLayout,
} from './useGraphLayout'
import type { GraphCanvasProps } from './GraphCanvas'

function createCanvasEngine() {
  return createGraphStageEngine({
    step: (nodes, edges, alpha, pinnedNodeId) => {
      stepGraphSimulation(
        nodes as unknown as SimulationNode[],
        edges as unknown as readonly GraphViewEdge[],
        alpha,
        pinnedNodeId,
      )
    },
  })
}

function useCanvasDisplayState(
  colorMode: GraphCanvasProps['colorMode'],
  viewMode: GraphCanvasProps['viewMode'],
  progressiveDisclosure: boolean,
  allowDisclosureModeSwitch: boolean,
  allowColorModeSwitch: boolean,
) {
  const [disclosureMode, setDisclosureMode] = useState<GraphDisclosureMode>(
    progressiveDisclosure ? 'progressive' : 'overview',
  )
  const [selectedColorMode, setSelectedColorMode] = useState<GraphExplorerView | 'kind'>(
    colorMode ?? 'technology',
  )
  const [view, setView] = useState<GraphViewMode>('graph')
  const [showAllLabels, setShowAllLabels] = useState(false)
  const [isSimulationPaused, setIsSimulationPaused] = useState(false)
  const isProgressive = allowDisclosureModeSwitch
    ? disclosureMode === 'progressive'
    : progressiveDisclosure
  const effectiveColorMode = colorMode
    ?? (allowColorModeSwitch ? selectedColorMode : 'kind')
  const effectiveView = viewMode ?? view

  return {
    disclosureMode,
    effectiveColorMode,
    effectiveView,
    isProgressive,
    isSimulationPaused,
    selectedColorMode,
    setDisclosureMode,
    setIsSimulationPaused,
    setSelectedColorMode,
    setShowAllLabels,
    setView,
    showAllLabels,
    view,
  }
}

function useExternalGraphFocus(
  focusNodeId: string | null,
  stageNodeIds: ReadonlySet<string>,
  focusExternal: (nodeId: string) => void,
  engine: ReturnType<typeof createCanvasEngine>,
) {
  const [appliedFocusId, setAppliedFocusId] = useState<string | null>(null)
  const externalFocusId = focusNodeId === '' ? null : focusNodeId

  if (
    externalFocusId !== appliedFocusId
    && (externalFocusId === null || stageNodeIds.has(externalFocusId))
  ) {
    setAppliedFocusId(externalFocusId)
    if (externalFocusId !== null) focusExternal(externalFocusId)
  }

  useEffect(() => {
    if (appliedFocusId !== null) engine.focusNode(appliedFocusId)
  }, [appliedFocusId, engine])
}

export function useGraphCanvasController({
  snapshot,
  colorMode,
  viewMode,
  hops,
  searchQuery,
  onViewModeChange,
  onColorModeChange,
  onHopsChange,
  onSearchQueryChange,
  focusNodeId = null,
  progressiveDisclosure = false,
  allowDisclosureModeSwitch = false,
  allowColorModeSwitch = false,
  onActiveNodeChange,
}: GraphCanvasProps) {
  const display = useCanvasDisplayState(
    colorMode,
    viewMode,
    progressiveDisclosure,
    allowDisclosureModeSwitch,
    allowColorModeSwitch,
  )
  const model = useMemo(() => buildGraphModel(snapshot), [snapshot])
  const modelNodeById = useMemo(
    () => new Map(model.nodes.map((node) => [node.id, node])),
    [model.nodes],
  )
  const engine = useMemo(() => createCanvasEngine(), [])
  const inspectorRef = useRef<HTMLElement>(null)
  const interaction = useGraphInteraction({
    model,
    nodeById: modelNodeById,
    engine,
    isProgressive: display.isProgressive,
    onActiveNodeChange,
  })
  const layout = useGraphLayout({
    model,
    filters: interaction.filters,
    pivotId: interaction.pivotId,
    expandedNodeIds: interaction.expandedNodeIds,
    maxHops: interaction.maxHops,
    isProgressive: display.isProgressive,
  })
  const axisValues = useMemo(
    () => (display.effectiveColorMode === 'kind'
      ? []
      : graphAxisValues(model.nodes, display.effectiveColorMode)),
    [display.effectiveColorMode, model.nodes],
  )
  const stageNodes = useMemo(() => buildStageNodes({
    nodes: layout.visibleNodes,
    edges: layout.visibleEdges,
    positions: layout.basePositions,
    width: layoutCanvasWidth,
    height: layoutCanvasHeight,
    colorMode: display.effectiveColorMode,
    axisValues,
  }), [
    axisValues,
    display.effectiveColorMode,
    layout.basePositions,
    layout.visibleEdges,
    layout.visibleNodes,
  ])
  const stageNodeIds = useMemo(
    () => new Set(stageNodes.map((node) => node.id)),
    [stageNodes],
  )
  const scene = useGraphSceneInput({
    stageNodes,
    filteredNodes: layout.filtered.nodes,
    nodeById: modelNodeById,
    search: interaction.filters.search,
    selectedNodeId: interaction.selectedNodeId,
    selectedEdgeId: interaction.selectedEdgeId,
    keyboardNodeId: interaction.keyboardNodeId,
    activePivotId: layout.activePivotId,
    expandableNodeIds: layout.expandableNodeIds,
    expandedNodeIds: interaction.expandedNodeIds,
    ego: layout.ego,
    colorMode: display.effectiveColorMode,
    isProgressive: display.isProgressive,
  })

  useExternalGraphFocus(
    focusNodeId,
    stageNodeIds,
    interaction.focusExternal,
    engine,
  )

  return {
    controls: {
      hops,
      onColorModeChange,
      onHopsChange,
      onSearchQueryChange,
      onViewModeChange,
      searchQuery,
    },
    display,
    engine,
    inspectorRef,
    interaction,
    layout,
    model,
    modelNodeById,
    scene,
    stageNodes,
  }
}

export function useGraphCanvasEffects(
  controller: ReturnType<typeof useGraphCanvasController>,
) {
  const { controls, display, engine, inspectorRef, interaction, stageNodes } = controller
  const engineLifecycleRef = useRef(0)
  const prefersReducedMotion = useMemo(() => (
    typeof window !== 'undefined'
      && typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  ), [])

  useEffect(() => {
    const lifecycle = engineLifecycleRef.current + 1
    engineLifecycleRef.current = lifecycle
    return () => {
      // React StrictMode 会按 setup → cleanup → setup 探测 Effect。engine 来自
      // useMemo，同一实例会被第二次 setup 复用；若 cleanup 立即 dispose，视口订阅、
      // 主题观察器和 renderer 会在真正挂载前就被永久拆掉。延后一枚微任务，让紧随
      // 其后的 StrictMode setup 先递增代次；真实卸载没有后继 setup，仍会正常释放。
      queueMicrotask(() => {
        if (engineLifecycleRef.current === lifecycle) engine.dispose()
      })
    }
  }, [engine])
  useEffect(() => engine.warm(0.9), [engine, stageNodes])
  useEffect(() => {
    const syncSimulation = () => engine.setSimulationEnabled(
      !display.isSimulationPaused
      && !prefersReducedMotion
      && (typeof document === 'undefined' || !document.hidden),
    )
    syncSimulation()
    document.addEventListener('visibilitychange', syncSimulation)
    return () => document.removeEventListener('visibilitychange', syncSimulation)
  }, [display.isSimulationPaused, engine, prefersReducedMotion])
  useEffect(() => {
    if (controls.hops !== undefined && interaction.maxHops !== controls.hops) {
      interaction.setMaxHops(controls.hops)
    }
  }, [controls.hops, interaction])
  useEffect(() => {
    if (
      controls.searchQuery !== undefined
      && interaction.filters.search !== controls.searchQuery
    ) {
      interaction.changeFilters({
        ...interaction.filters,
        search: controls.searchQuery,
      })
    }
  }, [controls.searchQuery, interaction])
  useEffect(() => {
    if (interaction.detailId !== null || interaction.selectedEdgeId !== null) {
      inspectorRef.current?.focus()
    }
  }, [inspectorRef, interaction.detailId, interaction.selectedEdgeId])
}
