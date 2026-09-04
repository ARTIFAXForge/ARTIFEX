import type { ReactNode } from 'react'

import type { GraphViewMode } from '../../components/graph/ui'
import type { GraphViewNode } from './graphModel'
import type { GraphExplorerView } from './graphAxis'
import type { GraphSnapshotExport } from './types'
import { GraphCanvasView } from './GraphCanvasView'
import {
  useGraphCanvasController,
  useGraphCanvasEffects,
} from './useGraphCanvasController'
import './GraphCanvas.css'
import './GraphInspector.css'

export type GraphCanvasProps = {
  snapshot: GraphSnapshotExport
  colorMode?: GraphExplorerView | 'kind'
  /** 外壳工作台的 URL 视图；未提供时保留画布自身的会话态。 */
  viewMode?: GraphViewMode | undefined
  /** 外壳工作台的 URL 跳数；未提供时保留画布自身的支点态。 */
  hops?: number | undefined
  /** 外壳工作台的 URL 节点搜索词；未提供时保留画布自身的筛选态。 */
  searchQuery?: string | undefined
  /** URL 中使用稳定业务标识；画布内部仍使用快照 element_id。 */
  pivotBusinessId?: string | undefined
  selectedBusinessId?: string | undefined
  kindFilters?: string[] | undefined
  relationFilters?: string[] | undefined
  categoryFilters?: string[] | undefined
  levelFilters?: string[] | undefined
  onViewModeChange?: ((mode: GraphViewMode) => void) | undefined
  onColorModeChange?: ((mode: GraphExplorerView | 'kind') => void) | undefined
  onHopsChange?: ((hops: number) => void) | undefined
  onSearchQueryChange?: ((query: string) => void) | undefined
  onPivotBusinessIdChange?: ((identifier: string | undefined) => void) | undefined
  onSelectedBusinessIdChange?: ((identifier: string | undefined) => void) | undefined
  onFocusBusinessIdsChange?: ((focus: {
    pivot?: string | undefined
    selection?: string | undefined
  }) => void) | undefined
  onFiltersChange?: ((filters: {
    kinds?: string[] | undefined
    rels?: string[] | undefined
    cat?: string[] | undefined
    lvl?: string[] | undefined
  }) => void) | undefined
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
