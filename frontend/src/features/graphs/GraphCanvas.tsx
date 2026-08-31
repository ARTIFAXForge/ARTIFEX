import type { ReactNode } from 'react'

import type { GraphViewNode } from './graphModel'
import type { GraphExplorerView } from './graphAxis'
import type { GraphSnapshotExport } from './types'
import { GraphCanvasView } from './GraphCanvasView'
import {
  useGraphCanvasController,
  useGraphCanvasEffects,
} from './useGraphCanvasController'
import './GraphCanvas.css'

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
 * 快照图谱画布的编排入口。状态与派生数据由 controller 管理，呈现块在 view 中；
 * 两者仍共享同一 GraphStage 引擎和命中模型。
 */
export function GraphCanvas(props: GraphCanvasProps): ReactNode {
  const controller = useGraphCanvasController(props)
  useGraphCanvasEffects(controller)

  return (
    <GraphCanvasView
      controller={controller}
      allowDisclosureModeSwitch={props.allowDisclosureModeSwitch}
      allowColorModeSwitch={props.allowColorModeSwitch}
      immersiveHint={props.immersiveHint}
      onDrillDownNode={props.onDrillDownNode}
    />
  )
}
