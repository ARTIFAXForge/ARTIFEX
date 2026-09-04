import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import {
  createGraphStageEngine,
  type GraphDisclosureMode,
  type GraphViewMode,
} from '../../components/graph/ui'
import {
  buildGraphModel,
  emptyGraphFilters,
  type GraphFilters,
  type GraphViewEdge,
} from './graphModel'
import { resolveNodeIdentifier } from '../../components/graph/model'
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

function sameSet(left: ReadonlySet<string>, right: ReadonlySet<string>): boolean {
  return left.size === right.size && [...left].every((value) => right.has(value))
}

function buildControlledFilters(
  model: ReturnType<typeof buildGraphModel>,
  props: GraphCanvasProps,
): GraphFilters {
  const defaults = emptyGraphFilters(model)
  const { kindFilters, relationFilters } = props
  return {
    kinds: kindFilters === undefined
      ? defaults.kinds
      : new Set([...defaults.kinds].filter((kind) => kindFilters.includes(kind))),
    relTypes: relationFilters === undefined
      ? defaults.relTypes
      : new Set([...defaults.relTypes].filter((type) => relationFilters.includes(type))),
    skillCategories: new Set(props.categoryFilters ?? []),
    jobLevels: new Set(props.levelFilters ?? []),
    search: props.searchQuery ?? '',
  }
}

function useGraphCanvasRouteState(
  model: ReturnType<typeof buildGraphModel>,
  props: GraphCanvasProps,
) {
  const {
    onFiltersChange,
    onFocusBusinessIdsChange,
    onPivotBusinessIdChange,
    onSelectedBusinessIdChange,
  } = props
  const businessIdByNodeId = useMemo(() => new Map(
    model.nodes.flatMap((node) => {
      const identifier = resolveNodeIdentifier(node)
      return identifier === null ? [] : [[node.id, identifier] as const]
    }),
  ), [model.nodes])
  const nodeIdByBusinessId = useMemo(() => {
    const result = new Map<string, string>()
    for (const [nodeId, identifier] of businessIdByNodeId) {
      if (!result.has(identifier)) result.set(identifier, nodeId)
    }
    return result
  }, [businessIdByNodeId])
  const controlledFilters = buildControlledFilters(model, props)
  const emitFilters = useCallback((filters: GraphFilters) => {
    if (!onFiltersChange) return
    const defaults = emptyGraphFilters(model)
    onFiltersChange({
      kinds: sameSet(filters.kinds, defaults.kinds) ? undefined : [...filters.kinds],
      rels: sameSet(filters.relTypes, defaults.relTypes) ? undefined : [...filters.relTypes],
      cat: filters.skillCategories.size === 0 ? undefined : [...filters.skillCategories],
      lvl: filters.jobLevels.size === 0 ? undefined : [...filters.jobLevels],
    })
  }, [model, onFiltersChange])
  const toBusinessId = useCallback((nodeId: string | null) => (
    nodeId === null ? undefined : businessIdByNodeId.get(nodeId)
  ), [businessIdByNodeId])
  const emitPivot = useCallback((nodeId: string | null) => {
    onPivotBusinessIdChange?.(toBusinessId(nodeId))
  }, [onPivotBusinessIdChange, toBusinessId])
  const emitSelection = useCallback((nodeId: string | null) => {
    onSelectedBusinessIdChange?.(toBusinessId(nodeId))
  }, [onSelectedBusinessIdChange, toBusinessId])
  const emitFocus = useCallback((pivotId: string | null, selectedNodeId: string | null) => {
    onFocusBusinessIdsChange?.({
      pivot: toBusinessId(pivotId),
      selection: toBusinessId(selectedNodeId),
    })
  }, [onFocusBusinessIdsChange, toBusinessId])
  const filterControls = [
    props.onFiltersChange,
    props.kindFilters,
    props.relationFilters,
    props.categoryFilters,
    props.levelFilters,
  ]
  const selectionControls = [
    props.onPivotBusinessIdChange,
    props.onSelectedBusinessIdChange,
    props.onFocusBusinessIdsChange,
    props.pivotBusinessId,
    props.selectedBusinessId,
  ]
  return {
    controlledFilters,
    controlledPivotId: props.pivotBusinessId
      ? nodeIdByBusinessId.get(props.pivotBusinessId) ?? null : null,
    controlledSelectedNodeId: props.selectedBusinessId
      ? nodeIdByBusinessId.get(props.selectedBusinessId) ?? null : null,
    emitFilters,
    emitFocus,
    emitPivot,
    emitSelection,
    filtersControlled: filterControls.some((value) => value !== undefined),
    selectionControlled: selectionControls.some((value) => value !== undefined),
  }
}

export function useGraphCanvasController(props: GraphCanvasProps) {
  const {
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
  } = props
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
  const routeState = useGraphCanvasRouteState(model, props)
  const engine = useMemo(() => createCanvasEngine(), [])
  const inspectorRef = useRef<HTMLElement>(null)
  const interaction = useGraphInteraction({
    model,
    nodeById: modelNodeById,
    engine,
    isProgressive: display.isProgressive,
    onActiveNodeChange,
    onPivotIdChange: routeState.emitPivot,
    onSelectedNodeIdChange: routeState.emitSelection,
    onFocusIdsChange: props.onFocusBusinessIdsChange ? routeState.emitFocus : undefined,
    onFiltersChange: routeState.emitFilters,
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
      ...routeState,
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
    if (!controls.filtersControlled && !controls.selectionControlled) return
    const sameSet = (left: ReadonlySet<string>, right: ReadonlySet<string>) => (
      left.size === right.size && [...left].every((value) => right.has(value))
    )
    const filtersMatch = !controls.filtersControlled || (
      sameSet(interaction.filters.kinds, controls.controlledFilters.kinds)
      && sameSet(interaction.filters.relTypes, controls.controlledFilters.relTypes)
      && sameSet(interaction.filters.skillCategories, controls.controlledFilters.skillCategories)
      && sameSet(interaction.filters.jobLevels, controls.controlledFilters.jobLevels)
      && interaction.filters.search === controls.controlledFilters.search
    )
    const selectionMatches = !controls.selectionControlled || (
      interaction.pivotId === controls.controlledPivotId
      && interaction.selectedNodeId === controls.controlledSelectedNodeId
    )
    if (filtersMatch && selectionMatches) return
    interaction.syncExternalState(
      controls.filtersControlled ? controls.controlledFilters : interaction.filters,
      controls.selectionControlled ? controls.controlledPivotId : interaction.pivotId,
      controls.selectionControlled
        ? controls.controlledSelectedNodeId
        : interaction.selectedNodeId,
    )
  }, [controls, interaction])
  useEffect(() => {
    if (interaction.detailId !== null || interaction.selectedEdgeId !== null) {
      inspectorRef.current?.focus()
    }
  }, [inspectorRef, interaction.detailId, interaction.selectedEdgeId])
}
