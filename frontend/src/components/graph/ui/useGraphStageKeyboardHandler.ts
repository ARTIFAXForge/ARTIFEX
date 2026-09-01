import {
  useRef,
  type KeyboardEvent as ReactKeyboardEvent,
  type RefObject,
} from 'react'

import { createSpatialNavigator, type NavigationDirection, type SpatialNavigator } from '../interaction/index.ts'
import type { GraphPoint } from '../model/index.ts'
import { useUiLanguage } from '../../../i18n/uiLanguage'
import type { GraphStageProps } from './GraphStage.tsx'

type KeyboardStageRefs = {
  positionVersionRef: RefObject<number>
}

const keyboardPanStep = 80
const directionByKey: Record<string, NavigationDirection> = {
  ArrowLeft: 'left',
  ArrowRight: 'right',
  ArrowUp: 'up',
  ArrowDown: 'down',
}

function panDelta(direction: NavigationDirection): GraphPoint {
  switch (direction) {
    case 'left':
      return { x: keyboardPanStep, y: 0 }
    case 'right':
      return { x: -keyboardPanStep, y: 0 }
    case 'up':
      return { x: 0, y: keyboardPanStep }
    case 'down':
      return { x: 0, y: -keyboardPanStep }
  }
}

export function useGraphStageKeyboardHandler(props: GraphStageProps, refs: KeyboardStageRefs) {
  const { text } = useUiLanguage()
  const navigatorRef = useRef<{ value: SpatialNavigator; version: number } | null>(null)
  function navigator(): SpatialNavigator {
    const cached = navigatorRef.current
    if (cached?.version === refs.positionVersionRef.current) return cached.value
    const value = createSpatialNavigator(props.nodes)
    navigatorRef.current = { value, version: refs.positionVersionRef.current }
    return value
  }
  const moveFocus = (direction: NavigationDirection): void => {
    const from = props.keyboardFocusId
      ?? props.selection.nodeId
      ?? navigator().nearest({ x: 0, y: 0 })
    if (from === null) return
    const next = props.keyboardFocusId === null ? from : navigator().next(from, direction)
    if (next === null) {
      props.onAnnounce(text('该方向没有更多节点。', 'There are no more nodes in that direction.'))
      return
    }
    props.onFocusNodeChange(next)
    props.engine.ensureVisible(next)
    props.onAnnounce(props.describeNode(next))
  }
  return (event: ReactKeyboardEvent<HTMLDivElement>): void => {
    const direction = directionByKey[event.key]
    if (direction !== undefined) {
      event.preventDefault()
      if (event.shiftKey) {
        const delta = panDelta(direction)
        props.engine.pan(delta.x, delta.y)
      } else moveFocus(direction)
      return
    }
    const enterTarget = props.keyboardFocusId ?? props.selection.nodeId
    if (event.key === 'Enter' && enterTarget !== null) {
      event.preventDefault()
      props.onSelectNode(enterTarget)
      props.onActivateNode(enterTarget)
    } else if (event.key === ' ' && props.keyboardFocusId !== null) {
      event.preventDefault()
      props.onTogglePivot(props.keyboardFocusId)
    } else if (event.key === '+' || event.key === '=') {
      event.preventDefault()
      props.engine.zoomStep(1)
    } else if (event.key === '-') {
      event.preventDefault()
      props.engine.zoomStep(-1)
    } else if (event.key === '0') {
      event.preventDefault()
      props.engine.fit()
    } else if (event.key === 'Escape' && props.onEscape()) {
      event.preventDefault()
      event.stopPropagation()
    }
  }
}
