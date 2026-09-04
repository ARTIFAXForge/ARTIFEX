import { useCallback, useState, type Dispatch, type SetStateAction } from 'react'

import type { GraphStageEngine } from '../../components/graph/ui'
import type { GraphViewNode } from './graphModel'

type GraphSelectionOptions = {
  nodeById: ReadonlyMap<string, GraphViewNode>
  engine: GraphStageEngine
  isProgressive: boolean
  onActiveNodeChange: ((node: GraphViewNode | null) => void) | undefined
  announce: (message: string) => void
  clearSearch: () => void
  onPivotIdChange?: ((nodeId: string | null) => void) | undefined
  onSelectedNodeIdChange?: ((nodeId: string | null) => void) | undefined
  onFocusIdsChange?: ((pivotId: string | null, selectedNodeId: string | null) => void) | undefined
}

type GraphSelectionCore = {
  pivotId: string | null
  setPivotId: Dispatch<SetStateAction<string | null>>
  expandedNodeIds: Set<string>
  setExpandedNodeIds: Dispatch<SetStateAction<Set<string>>>
  maxHops: number
  setMaxHops: Dispatch<SetStateAction<number>>
  detailId: string | null
  selectedEdgeId: string | null
  selectedNodeId: string | null
  keyboardNodeId: string | null
  setKeyboardNodeId: Dispatch<SetStateAction<string | null>>
  setSelectedNodeId: Dispatch<SetStateAction<string | null>>
  setSelectedEdgeId: Dispatch<SetStateAction<string | null>>
  setDetailId: Dispatch<SetStateAction<string | null>>
  emitActiveNode: (nodeId: string | null) => void
  emitRouteFocus: (pivotId: string | null, selectedNodeId: string | null) => void
  labelOf: (nodeId: string) => string
  clearSelection: () => void
  openDetail: (nodeId: string) => void
  closeDetail: () => void
  selectNode: (nodeId: string) => void
  selectEdge: (edgeId: string) => void
  focusExternal: (nodeId: string) => void
  syncExternalState: (pivotId: string | null, selectedNodeId: string | null) => void
}

function useGraphSelectionCore(
  options: Pick<
    GraphSelectionOptions,
    | 'nodeById'
    | 'engine'
    | 'onActiveNodeChange'
    | 'announce'
    | 'onPivotIdChange'
    | 'onSelectedNodeIdChange'
    | 'onFocusIdsChange'
  >,
): GraphSelectionCore {
  const {
    nodeById,
    engine,
    onActiveNodeChange,
    announce,
    onPivotIdChange,
    onSelectedNodeIdChange,
    onFocusIdsChange,
  } = options
  const [pivotId, setPivotId] = useState<string | null>(null)
  const [expandedNodeIds, setExpandedNodeIds] = useState<Set<string>>(() => new Set())
  const [maxHops, setMaxHops] = useState(2)
  const [detailId, setDetailId] = useState<string | null>(null)
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null)
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [keyboardNodeId, setKeyboardNodeId] = useState<string | null>(null)

  const labelOf = useCallback(
    (nodeId: string) => nodeById.get(nodeId)?.label ?? nodeId,
    [nodeById],
  )
  const emitActiveNode = useCallback((nodeId: string | null) => {
    onActiveNodeChange?.(nodeId === null ? null : nodeById.get(nodeId) ?? null)
  }, [nodeById, onActiveNodeChange])
  const emitRouteFocus = useCallback((nextPivotId: string | null, nextSelectedNodeId: string | null) => {
    if (onFocusIdsChange) {
      onFocusIdsChange(nextPivotId, nextSelectedNodeId)
      return
    }
    onPivotIdChange?.(nextPivotId)
    onSelectedNodeIdChange?.(nextSelectedNodeId)
  }, [onFocusIdsChange, onPivotIdChange, onSelectedNodeIdChange])
  const clearSelection = useCallback(() => {
    setSelectedNodeId(null)
    setSelectedEdgeId(null)
    setDetailId(null)
    setPivotId(null)
    setExpandedNodeIds(new Set())
    setMaxHops(2)
    emitActiveNode(null)
    emitRouteFocus(null, null)
  }, [emitActiveNode, emitRouteFocus])
  const openDetail = useCallback((nodeId: string) => {
    setSelectedNodeId(nodeId)
    setSelectedEdgeId(null)
    setDetailId(nodeId)
    emitActiveNode(nodeId)
    emitRouteFocus(pivotId, nodeId)
  }, [emitActiveNode, emitRouteFocus, pivotId])
  const closeDetail = useCallback(() => {
    setDetailId(null)
    setSelectedEdgeId(null)
    engine.focusSurface()
  }, [engine])
  const selectNode = useCallback((nodeId: string) => {
    setSelectedNodeId(nodeId)
    setSelectedEdgeId(null)
    emitActiveNode(nodeId)
    announce(`已选中 ${labelOf(nodeId)}。`)
    emitRouteFocus(pivotId, nodeId)
  }, [announce, emitActiveNode, emitRouteFocus, labelOf, pivotId])
  const selectEdge = useCallback((edgeId: string) => {
    setSelectedNodeId(null)
    setSelectedEdgeId(edgeId)
    setDetailId(null)
    emitActiveNode(null)
    announce('已选中一条关系。')
    emitRouteFocus(pivotId, null)
  }, [announce, emitActiveNode, emitRouteFocus, pivotId])
  const focusExternal = useCallback((nodeId: string) => {
    setSelectedNodeId(nodeId)
    setSelectedEdgeId(null)
    setKeyboardNodeId(nodeId)
  }, [])
  const syncExternalState = useCallback((nextPivotId: string | null, nextSelectedNodeId: string | null) => {
    setPivotId(nextPivotId)
    setSelectedNodeId(nextSelectedNodeId)
    setSelectedEdgeId(null)
    setDetailId(null)
    emitActiveNode(nextSelectedNodeId)
  }, [emitActiveNode])

  return {
    pivotId, setPivotId, expandedNodeIds, setExpandedNodeIds, maxHops, setMaxHops,
    detailId, selectedEdgeId, selectedNodeId, keyboardNodeId, setKeyboardNodeId,
    setSelectedNodeId, setSelectedEdgeId, setDetailId, emitActiveNode, emitRouteFocus, labelOf,
    clearSelection, openDetail, closeDetail, selectNode, selectEdge, focusExternal,
    syncExternalState,
  }
}

function useGraphDisclosureActions(
  core: GraphSelectionCore,
  options: Pick<
    GraphSelectionOptions,
    | 'engine'
    | 'isProgressive'
    | 'announce'
    | 'clearSearch'
    | 'onPivotIdChange'
    | 'onSelectedNodeIdChange'
    | 'onFocusIdsChange'
  >,
) {
  const { engine, isProgressive, announce, clearSearch } = options
  const togglePivot = useCallback((nodeId: string, canToggleExpansion: boolean) => {
    if (isProgressive) {
      if (!canToggleExpansion) {
        core.openDetail(nodeId)
        return
      }
      const isExpanded = core.expandedNodeIds.has(nodeId)
      core.setSelectedNodeId(nodeId)
      core.setSelectedEdgeId(null)
      core.setDetailId(null)
      core.emitActiveNode(nodeId)
      core.setExpandedNodeIds((current) => {
        const next = new Set(current)
        if (isExpanded) next.delete(nodeId)
        else next.add(nodeId)
        return next
      })
      core.setPivotId(isExpanded ? null : nodeId)
      core.emitRouteFocus(isExpanded ? null : nodeId, nodeId)
      clearSearch()
      announce(`${core.labelOf(nodeId)} 已${isExpanded ? '折叠' : '展开'}下一层。`)
      return
    }
    if (core.pivotId === nodeId) {
      core.clearSelection()
      announce('已取消支点，回到总览。')
      return
    }
    core.setSelectedNodeId(nodeId)
    core.setDetailId(null)
    core.setPivotId(nodeId)
    core.emitRouteFocus(nodeId, nodeId)
    core.setMaxHops(2)
    core.emitActiveNode(nodeId)
    clearSearch()
    announce(`已以 ${core.labelOf(nodeId)} 为支点展开。`)
  }, [announce, clearSearch, core, isProgressive])

  const showOnlyNeighbors = useCallback((nodeId: string, isNeighborView: boolean) => {
    if (isNeighborView) {
      core.clearSelection()
      return
    }
    core.setSelectedNodeId(nodeId)
    core.setSelectedEdgeId(null)
    core.setDetailId(null)
    core.setPivotId(nodeId)
    core.emitRouteFocus(nodeId, nodeId)
    core.setMaxHops(1)
    core.emitActiveNode(nodeId)
    announce(`只看 ${core.labelOf(nodeId)} 的相邻节点。`)
  }, [announce, core])

  const resetDisclosure = useCallback(() => {
    core.clearSelection()
    core.setKeyboardNodeId(null)
    engine.reset()
  }, [core, engine])

  return { togglePivot, showOnlyNeighbors, resetDisclosure }
}

export function useGraphSelection(options: GraphSelectionOptions) {
  const core = useGraphSelectionCore(options)
  const disclosure = useGraphDisclosureActions(core, options)
  const consumeEscape = useCallback((): boolean => {
    if (core.detailId !== null || core.selectedEdgeId !== null) {
      core.closeDetail()
      return true
    }
    if (core.selectedNodeId === null && core.pivotId === null) return false
    core.clearSelection()
    options.announce('已清除选中。')
    return true
  }, [core, options])

  return {
    pivotId: core.pivotId,
    expandedNodeIds: core.expandedNodeIds,
    maxHops: core.maxHops,
    detailId: core.detailId,
    selectedEdgeId: core.selectedEdgeId,
    selectedNodeId: core.selectedNodeId,
    keyboardNodeId: core.keyboardNodeId,
    setMaxHops: core.setMaxHops,
    setKeyboardNodeId: core.setKeyboardNodeId,
    clearSelection: core.clearSelection,
    openDetail: core.openDetail,
    closeDetail: core.closeDetail,
    selectNode: core.selectNode,
    selectEdge: core.selectEdge,
    focusExternal: core.focusExternal,
    syncExternalState: core.syncExternalState,
    consumeEscape,
    ...disclosure,
  }
}
