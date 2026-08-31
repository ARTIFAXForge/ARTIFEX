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
  colorMode: NonNullable<GraphCanvasProps['colorMode']>,
  progressiveDisclosure: boolean,
  allowDisclosureModeSwitch: boolean,
  allowColorModeSwitch: boolean,
) {
  const [disclosureMode, setDisclosureMode] = useState<GraphDisclosureMode>(
    progressiveDisclosure ? 'progressive' : 'overview',
  )
  const [selectedColorMode, setSelectedColorMode] = useState<GraphExplorerView>(
    colorMode === 'kind' ? 'technology' : colorMode,
  )
  const [view, setView] = useState<GraphViewMode>('graph')
  const [showAllLabels, setShowAllLabels] = useState(false)
  const [isSimulationPaused, setIsSimulationPaused] = useState(false)
  const isProgressive = allowDisclosureModeSwitch
    ? disclosureMode === 'progressive'
    : progressiveDisclosure
  const effectiveColorMode = allowColorModeSwitch ? selectedColorMode : colorMode

  return {
    disclosureMode,
    effectiveColorMode,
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
  colorMode = 'kind',
  focusNodeId = null,
  progressiveDisclosure = false,
  allowDisclosureModeSwitch = false,
  allowColorModeSwitch = false,
  onActiveNodeChange,
}: GraphCanvasProps) {
  const display = useCanvasDisplayState(
    colorMode,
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
  const { display, engine, inspectorRef, interaction, stageNodes } = controller
  const prefersReducedMotion = useMemo(() => (
    typeof window !== 'undefined'
      && typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  ), [])

  useEffect(() => () => engine.dispose(), [engine])
  useEffect(() => engine.warm(0.9), [engine, stageNodes])
  useEffect(() => {
    engine.setSimulationEnabled(!display.isSimulationPaused && !prefersReducedMotion)
  }, [display.isSimulationPaused, engine, prefersReducedMotion])
  useEffect(() => {
    if (interaction.detailId !== null || interaction.selectedEdgeId !== null) {
      inspectorRef.current?.focus()
    }
  }, [inspectorRef, interaction.detailId, interaction.selectedEdgeId])
}
