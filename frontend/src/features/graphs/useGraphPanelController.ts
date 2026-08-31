import { useCallback, useEffect, useRef, useState } from 'react'

import {
  clampPanelGeometry,
  getGraphPanelAriaMaxWidth,
  graphPanelDefaultWidth,
  graphPanelMinWidth,
} from './graphLayout'

function useGraphPanelState(targetSnapshotId: string) {
  const [isGraphPanelVisible, setIsGraphPanelVisible] = useState(true)
  const [graphPanelWidth, setGraphPanelWidth] = useState(graphPanelDefaultWidth)
  const [graphPanelAriaMaxWidth, setGraphPanelAriaMaxWidth] = useState(
    graphPanelDefaultWidth,
  )
  const [isCanvasCollapsed, setIsCanvasCollapsed] = useState(false)
  const [isResizingGraphPanel, setIsResizingGraphPanel] = useState(false)
  const [panelSnapshotRequest, setPanelSnapshotRequest] = useState(targetSnapshotId)
  const graphViewerTitleRef = useRef<HTMLHeadingElement>(null)
  const graphViewerReturnFocusRef = useRef<HTMLElement | null>(null)
  const snapshotOverviewRef = useRef<HTMLElement>(null)
  const graphSplitRef = useRef<HTMLDivElement>(null)

  if (panelSnapshotRequest !== targetSnapshotId) {
    setPanelSnapshotRequest(targetSnapshotId)
    setIsGraphPanelVisible(true)
    setIsCanvasCollapsed(false)
  }

  return {
    graphPanelAriaMaxWidth,
    graphPanelWidth,
    graphSplitRef,
    graphViewerReturnFocusRef,
    graphViewerTitleRef,
    isCanvasCollapsed,
    isGraphPanelVisible,
    isResizingGraphPanel,
    setGraphPanelAriaMaxWidth,
    setGraphPanelWidth,
    setIsCanvasCollapsed,
    setIsGraphPanelVisible,
    setIsResizingGraphPanel,
    snapshotOverviewRef,
  }
}

type PanelState = ReturnType<typeof useGraphPanelState>

function useCanvasFocus(state: PanelState, isCanvasStageOpen: boolean) {
  const {
    graphViewerReturnFocusRef,
    graphViewerTitleRef,
    snapshotOverviewRef,
  } = state
  const wasCanvasStageOpenRef = useRef(false)
  useEffect(() => {
    const wasOpen = wasCanvasStageOpenRef.current
    wasCanvasStageOpenRef.current = isCanvasStageOpen
    if (!isCanvasStageOpen || wasOpen) return
    graphViewerReturnFocusRef.current = snapshotOverviewRef.current
    const focusTarget = window.setTimeout(() => {
      graphViewerTitleRef.current?.focus()
    }, 0)
    return () => window.clearTimeout(focusTarget)
  }, [graphViewerReturnFocusRef, graphViewerTitleRef, isCanvasStageOpen, snapshotOverviewRef])
}

function useGraphPanelVisibility(state: PanelState, isCanvasStageAvailable: boolean) {
  const {
    graphPanelWidth,
    graphSplitRef,
    graphViewerReturnFocusRef,
    isCanvasCollapsed,
    isGraphPanelVisible,
    setIsCanvasCollapsed,
    setIsGraphPanelVisible,
    setIsResizingGraphPanel,
  } = state
  const isCanvasStageOpen = isCanvasStageAvailable && !isCanvasCollapsed
  const collapseGraphCanvas = useCallback(() => {
    setIsCanvasCollapsed(true)
    setIsGraphPanelVisible(true)
    setIsResizingGraphPanel(false)
    const returnTarget = graphViewerReturnFocusRef.current
    graphViewerReturnFocusRef.current = null
    if (returnTarget?.isConnected) window.setTimeout(() => returnTarget.focus(), 0)
  }, [graphViewerReturnFocusRef, setIsCanvasCollapsed, setIsGraphPanelVisible, setIsResizingGraphPanel])
  const expandGraphCanvas = useCallback(() => {
    const splitWidth = graphSplitRef.current?.getBoundingClientRect().width ?? 0
    if (
      splitWidth > 0
      && clampPanelGeometry(splitWidth, graphPanelWidth).collapsed
    ) setIsGraphPanelVisible(false)
    setIsCanvasCollapsed(false)
  }, [graphPanelWidth, graphSplitRef, setIsCanvasCollapsed, setIsGraphPanelVisible])
  const toggleGraphCanvasVisibility = useCallback(() => {
    if (isCanvasCollapsed) expandGraphCanvas()
    else collapseGraphCanvas()
  }, [collapseGraphCanvas, expandGraphCanvas, isCanvasCollapsed])
  const toggleGraphPanelVisibility = useCallback(() => {
    if (isGraphPanelVisible && isCanvasCollapsed) return
    setIsGraphPanelVisible((visible) => !visible)
  }, [isCanvasCollapsed, isGraphPanelVisible, setIsGraphPanelVisible])

  useCanvasFocus(state, isCanvasStageOpen)
  useGraphWorkspaceShortcuts({
    collapseGraphCanvas,
    isCanvasCollapsed,
    isCanvasStageAvailable,
    toggleGraphCanvasVisibility,
    toggleGraphPanelVisibility,
  })

  return {
    collapseGraphCanvas,
    expandGraphCanvas,
    isCanvasStageOpen,
    toggleGraphCanvasVisibility,
    toggleGraphPanelVisibility,
  }
}

function useGraphWorkspaceShortcuts({
  collapseGraphCanvas,
  isCanvasCollapsed,
  isCanvasStageAvailable,
  toggleGraphCanvasVisibility,
  toggleGraphPanelVisibility,
}: {
  collapseGraphCanvas: () => void
  isCanvasCollapsed: boolean
  isCanvasStageAvailable: boolean
  toggleGraphCanvasVisibility: () => void
  toggleGraphPanelVisibility: () => void
}) {
  const shortcutRef = useRef<(event: KeyboardEvent) => void>(() => undefined)
  function handleShortcut(event: KeyboardEvent) {
    const target = event.target
    const isEditingText = target instanceof HTMLElement
      && Boolean(target.closest('input, textarea, select, [contenteditable="true"]'))
    if (isEditingText) return
    if (event.key === 'Escape' && !event.defaultPrevented) {
      const activeElement = document.activeElement
      if (activeElement instanceof HTMLElement && activeElement.closest('dialog[open]')) return
      if (isCanvasCollapsed) return
      event.preventDefault()
      collapseGraphCanvas()
    } else if (event.ctrlKey && event.altKey && event.key.toLowerCase() === 'b') {
      event.preventDefault()
      toggleGraphPanelVisibility()
    } else if (event.ctrlKey && event.altKey && event.key.toLowerCase() === 'g') {
      event.preventDefault()
      toggleGraphCanvasVisibility()
    }
  }

  useEffect(() => {
    shortcutRef.current = handleShortcut
  })

  useEffect(() => {
    if (!isCanvasStageAvailable) return
    const dispatch = (event: KeyboardEvent) => shortcutRef.current(event)
    window.addEventListener('keydown', dispatch)
    return () => window.removeEventListener('keydown', dispatch)
  }, [isCanvasStageAvailable])
}

function useGraphPanelSizing(state: PanelState, isCanvasStageAvailable: boolean) {
  const { graphPanelWidth, graphSplitRef, setGraphPanelWidth, setIsCanvasCollapsed } = state
  const getGraphSplitWidth = useCallback(
    () => graphSplitRef.current?.getBoundingClientRect().width ?? 0,
    [graphSplitRef],
  )
  const setGraphPanelWidthWithinBounds = useCallback((nextWidth: number) => {
    const geometry = clampPanelGeometry(getGraphSplitWidth(), nextWidth)
    setIsCanvasCollapsed(geometry.collapsed)
    setGraphPanelWidth(geometry.width)
  }, [getGraphSplitWidth, setGraphPanelWidth, setIsCanvasCollapsed])
  const adjustGraphPanelWidth = useCallback((delta: number) => {
    setGraphPanelWidthWithinBounds(graphPanelWidth + delta)
  }, [graphPanelWidth, setGraphPanelWidthWithinBounds])

  useGraphPanelResizeObserver(state, isCanvasStageAvailable)
  useGraphPanelPointerResize(state)
  return { adjustGraphPanelWidth, getGraphSplitWidth, setGraphPanelWidthWithinBounds }
}

function useGraphPanelResizeObserver(state: PanelState, isCanvasStageAvailable: boolean) {
  const {
    graphPanelWidth,
    graphSplitRef,
    isCanvasCollapsed,
    isGraphPanelVisible,
    setGraphPanelAriaMaxWidth,
    setGraphPanelWidth,
    setIsCanvasCollapsed,
  } = state
  useEffect(() => {
    if (!isCanvasStageAvailable) return
    const split = graphSplitRef.current
    if (!split) return
    function updateGraphPanelAriaMaxWidth() {
      const width = split?.getBoundingClientRect().width ?? 0
      const geometry = clampPanelGeometry(width, graphPanelWidth)
      if (
        width > 0
        && isGraphPanelVisible
        && !isCanvasCollapsed
        && geometry.collapsed
      ) {
        setIsCanvasCollapsed(true)
        setGraphPanelWidth(geometry.width)
      }
      setGraphPanelAriaMaxWidth(getGraphPanelAriaMaxWidth(
        width,
        isCanvasCollapsed || geometry.collapsed,
      ))
    }
    updateGraphPanelAriaMaxWidth()
    const observer = typeof ResizeObserver === 'undefined'
      ? null
      : new ResizeObserver(updateGraphPanelAriaMaxWidth)
    observer?.observe(split)
    return () => observer?.disconnect()
  }, [
    graphPanelWidth,
    graphSplitRef,
    isCanvasCollapsed,
    isCanvasStageAvailable,
    isGraphPanelVisible,
    setGraphPanelAriaMaxWidth,
    setGraphPanelWidth,
    setIsCanvasCollapsed,
  ])
}

function useGraphPanelPointerResize(state: PanelState) {
  const {
    graphSplitRef,
    isResizingGraphPanel,
    setGraphPanelWidth,
    setIsCanvasCollapsed,
    setIsResizingGraphPanel,
  } = state
  useEffect(() => {
    if (!isResizingGraphPanel) return
    function handlePointerMove(event: PointerEvent) {
      const split = graphSplitRef.current
      if (!split) return
      const rect = split.getBoundingClientRect()
      const geometry = clampPanelGeometry(
        rect.width,
        Math.floor(event.clientX - rect.left),
      )
      setIsCanvasCollapsed(geometry.collapsed)
      setGraphPanelWidth(geometry.width)
    }
    const stopResizing = () => setIsResizingGraphPanel(false)
    window.addEventListener('pointermove', handlePointerMove)
    window.addEventListener('pointerup', stopResizing)
    window.addEventListener('pointercancel', stopResizing)
    return () => {
      window.removeEventListener('pointermove', handlePointerMove)
      window.removeEventListener('pointerup', stopResizing)
      window.removeEventListener('pointercancel', stopResizing)
    }
  }, [
    graphSplitRef,
    isResizingGraphPanel,
    setGraphPanelWidth,
    setIsCanvasCollapsed,
    setIsResizingGraphPanel,
  ])
}

export function useGraphPanelController(
  targetSnapshotId: string,
  isCanvasStageAvailable: boolean,
) {
  const state = useGraphPanelState(targetSnapshotId)
  const visibility = useGraphPanelVisibility(state, isCanvasStageAvailable)
  const sizing = useGraphPanelSizing(state, isCanvasStageAvailable)
  return { ...state, ...visibility, ...sizing, isCanvasStageAvailable }
}

export { graphPanelMinWidth }
export type GraphPanelController = ReturnType<typeof useGraphPanelController>
