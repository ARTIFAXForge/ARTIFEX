/**
 * 画布舞台的 DOM 外壳。
 *
 * 引擎生命周期、指针状态机和键盘导航分别由 useGraphStageController 内部的小型
 * 控制器负责；这里仅保留真实 canvas 与无障碍描述元素，避免交互状态重新进入
 * React 渲染路径。
 */

import { useId, type ReactNode } from 'react'

import type {
  SceneEdgeInput,
  SceneEmphasis,
  SceneFilters,
  SceneSelection,
} from '../renderer/index.ts'
import type { GraphStageEngine, StageNode } from './graphStageEngine.ts'
import { useGraphStageController } from './useGraphStageController.ts'

export type GraphStageProps = {
  engine: GraphStageEngine
  nodes: readonly StageNode[]
  edges: readonly SceneEdgeInput[]
  selection: SceneSelection
  emphasis: SceneEmphasis
  filters: SceneFilters
  showAllLabels: boolean
  label: string
  roleDescription: string
  keyboardFocusId: string | null
  describeNode: (nodeId: string) => string
  onFocusNodeChange: (nodeId: string) => void
  onSelectNode: (nodeId: string) => void
  onActivateNode: (nodeId: string) => void
  onTogglePivot: (nodeId: string) => void
  onClearSelection: () => void
  onAnnounce: (message: string) => void
  /** 返回 true 表示这一层消费掉了 Escape；返回 false 则放行给宿主。 */
  onEscape: () => boolean
}

export function GraphStage(props: GraphStageProps): ReactNode {
  const descriptorId = `${useId()}-graph-focus`
  const {
    surfaceRef,
    canvasRef,
    descriptorRef,
    onPointerDown,
    onPointerMove,
    onPointerUp,
    onPointerCancel,
    onDoubleClick,
    onKeyDown,
    onBlur,
  } = useGraphStageController(props)
  const description = props.keyboardFocusId === null
    ? ''
    : props.describeNode(props.keyboardFocusId)

  return (
    <div
      ref={surfaceRef}
      className="graph-canvas__surface"
      role="application"
      aria-roledescription={props.roleDescription}
      aria-label={props.label}
      {...(props.keyboardFocusId === null
        ? {}
        : { 'aria-activedescendant': descriptorId })}
      tabIndex={0}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerCancel}
      onDoubleClick={onDoubleClick}
      onKeyDown={onKeyDown}
      onBlur={onBlur}
    >
      <canvas ref={canvasRef} className="graph-canvas__canvas" aria-hidden="true" />
      <span
        ref={descriptorRef}
        id={descriptorId}
        className="graph-canvas__focus-descriptor"
        role="img"
        aria-label={description}
      />
    </div>
  )
}
