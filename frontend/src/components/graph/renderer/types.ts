/**
 * 渲染层的类型面与后端端口。
 *
 * `Scene` 是一份**已经算完的绘制清单**：所有视觉决策（半径、颜色、透明度、
 * 标签取舍、LOD、视口裁剪）都在 buildScene 里做完，后端只负责把命令画出去。
 * 这样才能做到「换渲染后端不改视觉」，也才能在没有 DOM 的 node --test 里断言视觉。
 *
 * 端口隔离是为了将来能把 Canvas2D 换成 WebGL 而不改上层。
 * **本次明确不上 WebGL**：PERFORMANCE_BUDGET.md 的 XL 档（> 5000 节点）默认走表格
 * 视图，L 档 5000 节点 30fps 用 Canvas2D + LOD 可以达成，引入 WebGL 会带来
 * 着色器、上下文丢失恢复和字体纹理三块新负担，性价比不成立。
 */

import type { GraphNodeKind } from '../model/graphTypes.ts'

/** PERFORMANCE_BUDGET.md 的规模分档。 */
export type GraphLodTier = 'S' | 'M' | 'L' | 'XL'

/** 标签策略：全隐藏 / 只画强调项 / 按 top-degree 预算 / 全部。 */
export type LabelPolicy = 'none' | 'emphasis' | 'budget' | 'all'

export type EdgeDrawCommand = {
  kind: 'edge'
  id: string
  x1: number
  y1: number
  x2: number
  y2: number
  strokeWidth: number
  strokeOpacity: number
  color: string
}

export type NodeDrawCommand = {
  kind: 'node'
  id: string
  x: number
  y: number
  radius: number
  fill: string
  strokeColor: string
  strokeWidth: number
  opacity: number
  /** 该点代表多个被合并的节点时 > 1，用于画聚合计数。 */
  aggregateCount: number
  nodeKind: GraphNodeKind
}

export type LabelDrawCommand = {
  kind: 'label'
  id: string
  x: number
  y: number
  text: string
  color: string
  background: string
  font: string
  opacity: number
}

/** 可展开 / 已展开节点的外圈虚线环。 */
export type RingDrawCommand = {
  kind: 'ring'
  id: string
  x: number
  y: number
  radius: number
  color: string
  dashed: boolean
  opacity: number
}

/** 键盘焦点环，与选中态分开画，避免二者互相遮蔽。 */
export type FocusDrawCommand = {
  kind: 'focus'
  id: string
  x: number
  y: number
  radius: number
  color: string
  /**
   * 跟随节点一起压暗。焦点节点被别人的选中态压暗时，
   * 若这圈仍是全强度，画面上就会出现一个里面看不到节点的空心圈。
   */
  opacity: number
  strokeWidth: number
}

export type DrawCommand =
  | EdgeDrawCommand
  | NodeDrawCommand
  | LabelDrawCommand
  | RingDrawCommand
  | FocusDrawCommand

/** 一帧的统计口径，既给性能面板看，也给单测断言 LOD 是否真的生效。 */
export type SceneStats = {
  tier: GraphLodTier
  labelPolicy: LabelPolicy
  nodeCount: number
  edgeCount: number
  /** 因视口裁剪而未进入绘制清单的边数。 */
  culledEdgeCount: number
  /** 因视口裁剪而未进入绘制清单的节点数。 */
  culledNodeCount: number
  /** 因避让或预算被丢弃的标签数。 */
  droppedLabelCount: number
  aggregated: boolean
}

export type Scene = {
  width: number
  height: number
  devicePixelRatio: number
  background: string
  /** 绘制顺序即数组顺序：边 → 环 → 节点 → 焦点 → 标签。 */
  edges: EdgeDrawCommand[]
  rings: RingDrawCommand[]
  nodes: NodeDrawCommand[]
  focus: FocusDrawCommand[]
  labels: LabelDrawCommand[]
  stats: SceneStats
}

/**
 * 渲染后端端口。实现方只做「把 Scene 画出来」，不得反过来决定任何视觉规则。
 */
export type GraphRenderer = {
  mount(canvas: HTMLCanvasElement): void
  render(scene: Scene): void
  resize(width: number, height: number, devicePixelRatio: number): void
  dispose(): void
}

/** 按绘制顺序摊平成一维命令流，供测试与调试遍历。 */
export function flattenScene(scene: Scene): DrawCommand[] {
  return [
    ...scene.edges,
    ...scene.rings,
    ...scene.nodes,
    ...scene.focus,
    ...scene.labels,
  ]
}

export function emptyScene(
  width: number,
  height: number,
  devicePixelRatio = 1,
  background = 'transparent',
): Scene {
  return {
    width,
    height,
    devicePixelRatio,
    background,
    edges: [],
    rings: [],
    nodes: [],
    focus: [],
    labels: [],
    stats: {
      tier: 'S',
      labelPolicy: 'none',
      nodeCount: 0,
      edgeCount: 0,
      culledEdgeCount: 0,
      culledNodeCount: 0,
      droppedLabelCount: 0,
      aggregated: false,
    },
  }
}
