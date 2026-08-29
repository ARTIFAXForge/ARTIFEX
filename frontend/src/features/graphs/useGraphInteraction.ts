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

export type GraphInteractionOptions = {
  model: GraphModel
  nodeById: ReadonlyMap<string, GraphViewNode>
  engine: GraphStageEngine
  isProgressive: boolean
  onActiveNodeChange: ((node: GraphViewNode | null) => void) | undefined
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
}

export function useGraphInteraction(
  options: GraphInteractionOptions,
): GraphInteraction {
  const { model, nodeById, engine, isProgressive, onActiveNodeChange } = options
  const [filters, setFilters] = useState<GraphFilters>(() => emptyGraphFilters(model))
  const [pivotId, setPivotId] = useState<string | null>(null)
  const [expandedNodeIds, setExpandedNodeIds] = useState<Set<string>>(() => new Set())
  const [maxHops, setMaxHops] = useState(2)
  const [detailId, setDetailId] = useState<string | null>(null)
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null)
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [keyboardNodeId, setKeyboardNodeId] = useState<string | null>(null)
  const [activeFilterMenu, setActiveMenu] = useState<GraphFilterMenuKey | null>(null)
  const [announcement, setAnnouncement] = useState('')
  const filterTriggerRef = useRef<HTMLButtonElement | null>(null)

  const announce = useCallback((message: string) => setAnnouncement(message), [])

  const labelOf = useCallback(
    (nodeId: string) => nodeById.get(nodeId)?.label ?? nodeId,
    [nodeById],
  )

  const emitActiveNode = useCallback((nodeId: string | null) => {
    onActiveNodeChange?.(nodeId === null ? null : nodeById.get(nodeId) ?? null)
  }, [nodeById, onActiveNodeChange])

  const clearSelection = useCallback(() => {
    setSelectedNodeId(null)
    setSelectedEdgeId(null)
    setDetailId(null)
    setPivotId(null)
    setExpandedNodeIds(new Set())
    setMaxHops(2)
    emitActiveNode(null)
  }, [emitActiveNode])

  const openDetail = useCallback((nodeId: string) => {
    setSelectedNodeId(nodeId)
    setSelectedEdgeId(null)
    setDetailId(nodeId)
    emitActiveNode(nodeId)
  }, [emitActiveNode])

  const closeDetail = useCallback(() => {
    setDetailId(null)
    setSelectedEdgeId(null)
    engine.focusSurface()
  }, [engine])

  const changeFilters = useCallback((next: GraphFilters) => {
    setFilters(next)
    const result = applyGraphFilters(model, next)
    announce(`筛选后显示 ${result.nodes.length} 个节点、${result.edges.length} 条关系。`)
  }, [announce, model])

  const togglePivot = useCallback((nodeId: string, canToggleExpansion: boolean) => {
    if (isProgressive) {
      if (!canToggleExpansion) {
        openDetail(nodeId)
        return
      }
      const isExpanded = expandedNodeIds.has(nodeId)
      setSelectedNodeId(nodeId)
      setSelectedEdgeId(null)
      setDetailId(null)
      emitActiveNode(nodeId)
      setExpandedNodeIds((current) => {
        const next = new Set(current)
        if (isExpanded) next.delete(nodeId)
        else next.add(nodeId)
        return next
      })
      setPivotId(isExpanded ? null : nodeId)
      setFilters((current) => (current.search ? { ...current, search: '' } : current))
      announce(`${labelOf(nodeId)} 已${isExpanded ? '折叠' : '展开'}下一层。`)
      return
    }
    if (pivotId === nodeId) {
      clearSelection()
      announce('已取消支点，回到总览。')
      return
    }
    setSelectedNodeId(nodeId)
    setDetailId(null)
    setPivotId(nodeId)
    setMaxHops(2)
    emitActiveNode(nodeId)
    // 搜索负责定位节点；设为支点后必须恢复完整数据，才能展开它的真实邻居。
    setFilters((current) => (current.search ? { ...current, search: '' } : current))
    announce(`已以 ${labelOf(nodeId)} 为支点展开。`)
  }, [announce, clearSelection, emitActiveNode, expandedNodeIds, isProgressive, labelOf, openDetail, pivotId])

  const handleEscape = useCallback((): boolean => {
    if (activeFilterMenu !== null) {
      setActiveMenu(null)
      filterTriggerRef.current?.focus()
      return true
    }
    if (detailId !== null || selectedEdgeId !== null) {
      closeDetail()
      return true
    }
    if (selectedNodeId !== null || pivotId !== null) {
      clearSelection()
      announce('已清除选中。')
      return true
    }
    return false
  }, [activeFilterMenu, announce, clearSelection, closeDetail, detailId, pivotId, selectedEdgeId, selectedNodeId])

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

  const selectNode = useCallback((nodeId: string) => {
    setSelectedNodeId(nodeId)
    setSelectedEdgeId(null)
    // 这里刻意**不**设键盘焦点。焦点环是 :focus-visible 语义的东西，
    // 指针点一下就在节点外面套一圈大光环，既没必要也很吵；
    // 选中本身已经由节点自己的描边表达。键盘导航才设焦点。
    emitActiveNode(nodeId)
    announce(`已选中 ${labelOf(nodeId)}。`)
  }, [announce, emitActiveNode, labelOf])

  const selectEdge = useCallback((edgeId: string) => {
    setSelectedNodeId(null)
    setSelectedEdgeId(edgeId)
    setDetailId(null)
    emitActiveNode(null)
    announce('已选中一条关系。')
  }, [announce, emitActiveNode])

  const showOnlyNeighbors = useCallback((nodeId: string, isNeighborView: boolean) => {
    if (isNeighborView) {
      clearSelection()
      return
    }
    setSelectedNodeId(nodeId)
    setSelectedEdgeId(null)
    setDetailId(null)
    setPivotId(nodeId)
    setMaxHops(1)
    emitActiveNode(nodeId)
    announce(`只看 ${labelOf(nodeId)} 的相邻节点。`)
  }, [announce, clearSelection, emitActiveNode, labelOf])

  const resetDisclosure = useCallback(() => {
    clearSelection()
    setActiveMenu(null)
    setKeyboardNodeId(null)
    engine.reset()
  }, [clearSelection, engine])

  const focusExternal = useCallback((nodeId: string) => {
    setSelectedNodeId(nodeId)
    setSelectedEdgeId(null)
    setKeyboardNodeId(nodeId)
  }, [])

  return {
    filters,
    pivotId,
    expandedNodeIds,
    maxHops,
    detailId,
    selectedEdgeId,
    selectedNodeId,
    keyboardNodeId,
    activeFilterMenu,
    announcement,
    setMaxHops,
    setKeyboardNodeId,
    setActiveFilterMenu,
    announce,
    changeFilters,
    resetFilters,
    clearSelection,
    openDetail,
    closeDetail,
    selectNode,
    selectEdge,
    togglePivot,
    showOnlyNeighbors,
    handleEscape,
    resetDisclosure,
    focusExternal,
  }
}
