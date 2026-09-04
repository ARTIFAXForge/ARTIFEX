/**
 * 画布的选择 / 披露 / 播报状态机。
 *
 * 从 GraphCanvas 拆出来的原因不只是行数：这些状态互相牵制（打开详情要清掉边选中、
 * 设支点要清掉搜索、Esc 要按层级依次消费），散在一个 600 行的组件里根本看不出
 * 它们是一台状态机。
 *
 * 两条纪律：
 * - 播报发生在**触发它的那个事件里**，不放 effect。effect 里 setState 会多跑一轮
 *   渲染，而且同一轮里后发的播报会盖掉先发的。
 * - 支点/展开切换需要「该节点能不能展开」，那是布局层的结论，所以由调用方作为
 *   参数传进来，避免这个 hook 反向依赖 useGraphLayout。
 */

import { useCallback, useRef, useState } from 'react'

import {
  applyGraphFilters,
  emptyGraphFilters,
  type GraphFilters,
  type GraphModel,
  type GraphViewNode,
} from './graphModel'
import type { GraphFilterMenuKey, GraphStageEngine } from '../../components/graph/ui'
import { useGraphSelection } from './useGraphSelection'

export type GraphInteractionOptions = {
  model: GraphModel
  nodeById: ReadonlyMap<string, GraphViewNode>
  engine: GraphStageEngine
  isProgressive: boolean
  onActiveNodeChange: ((node: GraphViewNode | null) => void) | undefined
  onPivotIdChange?: ((nodeId: string | null) => void) | undefined
  onSelectedNodeIdChange?: ((nodeId: string | null) => void) | undefined
  onFocusIdsChange?: ((pivotId: string | null, selectedNodeId: string | null) => void) | undefined
  onFiltersChange?: ((filters: GraphFilters) => void) | undefined
}

export type GraphInteraction = {
  filters: GraphFilters
  pivotId: string | null
  expandedNodeIds: Set<string>
  maxHops: number
  detailId: string | null
  selectedEdgeId: string | null
  selectedNodeId: string | null
  keyboardNodeId: string | null
  activeFilterMenu: GraphFilterMenuKey | null
  announcement: string
  setMaxHops: (hops: number) => void
  setKeyboardNodeId: (nodeId: string | null) => void
  setActiveFilterMenu: (
    menu: GraphFilterMenuKey | null,
    trigger: HTMLButtonElement | null,
  ) => void
  announce: (message: string) => void
  changeFilters: (next: GraphFilters) => void
  resetFilters: () => void
  clearSelection: () => void
  openDetail: (nodeId: string) => void
  closeDetail: () => void
  selectNode: (nodeId: string) => void
  selectEdge: (edgeId: string) => void
  /** `canToggleExpansion` 由调用方按渐进披露的隐藏子节点数算出。 */
  togglePivot: (nodeId: string, canToggleExpansion: boolean) => void
  showOnlyNeighbors: (nodeId: string, isNeighborView: boolean) => void
  /** 返回 true 表示这一层消费掉了 Escape。 */
  handleEscape: () => boolean
  resetDisclosure: () => void
  focusExternal: (nodeId: string) => void
  syncExternalState: (
    filters: GraphFilters,
    pivotId: string | null,
    selectedNodeId: string | null,
  ) => void
}

export function useGraphInteraction(
  options: GraphInteractionOptions,
): GraphInteraction {
  const {
    model,
    nodeById,
    engine,
    isProgressive,
    onActiveNodeChange,
    onFiltersChange,
  } = options
  const [filters, setFilters] = useState<GraphFilters>(() => emptyGraphFilters(model))
  const [activeFilterMenu, setActiveMenu] = useState<GraphFilterMenuKey | null>(null)
  const [announcement, setAnnouncement] = useState('')
  const filterTriggerRef = useRef<HTMLButtonElement | null>(null)

  const announce = useCallback((message: string) => setAnnouncement(message), [])
  const clearSearch = useCallback(() => {
    setFilters((current) => (current.search ? { ...current, search: '' } : current))
  }, [])
  const selection = useGraphSelection({
    nodeById,
    engine,
    isProgressive,
    onActiveNodeChange,
    announce,
    clearSearch,
    onPivotIdChange: options.onPivotIdChange,
    onSelectedNodeIdChange: options.onSelectedNodeIdChange,
    onFocusIdsChange: options.onFocusIdsChange,
  })

  const changeFilters = useCallback((next: GraphFilters) => {
    setFilters(next)
    onFiltersChange?.(next)
    const result = applyGraphFilters(model, next)
    announce(`筛选后显示 ${result.nodes.length} 个节点、${result.edges.length} 条关系。`)
  }, [announce, model, onFiltersChange])

  const syncExternalState = useCallback((
    nextFilters: GraphFilters,
    pivotId: string | null,
    selectedNodeId: string | null,
  ) => {
    setFilters(nextFilters)
    selection.syncExternalState(pivotId, selectedNodeId)
  }, [selection])

  const handleEscape = useCallback((): boolean => {
    if (activeFilterMenu !== null) {
      setActiveMenu(null)
      filterTriggerRef.current?.focus()
      return true
    }
    return selection.consumeEscape()
  }, [activeFilterMenu, selection])

  const setActiveFilterMenu = useCallback((
    menu: GraphFilterMenuKey | null,
    trigger: HTMLButtonElement | null,
  ) => {
    filterTriggerRef.current = trigger
    setActiveMenu(menu)
  }, [])

  const resetFilters = useCallback(() => {
    changeFilters(emptyGraphFilters(model))
    setActiveMenu(null)
  }, [changeFilters, model])

  const resetDisclosure = useCallback(() => {
    selection.resetDisclosure()
    setActiveMenu(null)
  }, [selection])

  return {
    filters,
    pivotId: selection.pivotId,
    expandedNodeIds: selection.expandedNodeIds,
    maxHops: selection.maxHops,
    detailId: selection.detailId,
    selectedEdgeId: selection.selectedEdgeId,
    selectedNodeId: selection.selectedNodeId,
    keyboardNodeId: selection.keyboardNodeId,
    activeFilterMenu,
    announcement,
    setMaxHops: selection.setMaxHops,
    setKeyboardNodeId: selection.setKeyboardNodeId,
    setActiveFilterMenu,
    announce,
    changeFilters,
    resetFilters,
    clearSelection: selection.clearSelection,
    openDetail: selection.openDetail,
    closeDetail: selection.closeDetail,
    selectNode: selection.selectNode,
    selectEdge: selection.selectEdge,
    togglePivot: selection.togglePivot,
    showOnlyNeighbors: selection.showOnlyNeighbors,
    handleEscape,
    resetDisclosure,
    focusExternal: selection.focusExternal,
    syncExternalState,
  }
}
