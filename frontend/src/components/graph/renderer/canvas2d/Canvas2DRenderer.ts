/**
 * Canvas 2D 渲染后端：`GraphRenderer` 端口的唯一实现。
 *
 * 这一层**只把 Scene 里的命令画出来**，不做任何视觉判断。半径、颜色、透明度、
 * 标签取舍全部在 buildScene 里定好了；这里连一次 `getComputedStyle` 都不调，
 * 颜色一律取自命令自带的字段（它们来自帧外解析的 palette）。
 *
 * 为什么直接 `arc` 而不是预渲染精灵图集：
 * 图集要按「填充色 × 描边色 × 描边宽 × 量化半径」建键，而这四项都会随选中、
 * 悬停、搜索命中、主题切换和缩放实时变化 —— 命中率低、失效重建频繁。
 * PERFORMANCE_BUDGET.md 的 L 档上限是 5000 节点，且低倍率下 buildScene 已经
 * 把它们合并成几百个聚合点，`arc + fill` 的路径开销远低于图集的重建开销。
 * 真要上图集，应该等 WebGL 车道一起做，那时纹理本来就要建。
 */

import type {
  EdgeDrawCommand,
  FocusDrawCommand,
  GraphRenderer,
  LabelDrawCommand,
  NodeDrawCommand,
  RingDrawCommand,
  Scene,
} from '../types.ts'

export type Canvas2DRendererOptions = {
  /** 注入上下文工厂，供无 DOM 的单测用假上下文断言绘制顺序。 */
  createContext?: (canvas: HTMLCanvasElement) => CanvasRenderingContext2D | null
  /**
   * 聚合点计数用的字体。`NodeDrawCommand` 不带字体（它不是标签），
   * 所以由调用方以函数形式提供，主题换字体时下一帧即生效。
   */
  aggregateFont?: () => string
}

function defaultAggregateFont(): string {
  return '600 9px system-ui, sans-serif'
}

function defaultCreateContext(
  canvas: HTMLCanvasElement,
): CanvasRenderingContext2D | null {
  try {
    return canvas.getContext('2d')
  } catch {
    // jsdom 不实现 getContext；渲染降级为空操作而不是让整棵树崩掉。
    return null
  }
}

function drawEdges(
  context: CanvasRenderingContext2D,
  edges: readonly EdgeDrawCommand[],
): void {
  const batches: Array<{
    color: string
    strokeWidth: number
    strokeOpacity: number
    edges: EdgeDrawCommand[]
  }> = []
  for (const edge of edges) {
    let batch: (typeof batches)[number] | undefined
    for (const candidate of batches) {
      if (
        candidate.color === edge.color
        && candidate.strokeWidth === edge.strokeWidth
        && candidate.strokeOpacity === edge.strokeOpacity
      ) {
        batch = candidate
        break
      }
    }
    if (batch === undefined) {
      batch = {
        color: edge.color,
        strokeWidth: edge.strokeWidth,
        strokeOpacity: edge.strokeOpacity,
        edges: [],
      }
      batches.push(batch)
    }
    batch.edges.push(edge)
  }

  // Canvas 每次 stroke 都会向栅格器提交一次路径。边多时逐条提交会占掉拖动帧
  // 的大部分时间；同样式边在节点下方没有顺序语义，可以合成一条多子路径。
  for (const batch of batches) {
    context.strokeStyle = batch.color
    context.lineWidth = batch.strokeWidth
    context.globalAlpha = batch.strokeOpacity
    context.beginPath()
    for (const edge of batch.edges) {
      context.moveTo(edge.x1, edge.y1)
      context.lineTo(edge.x2, edge.y2)
    }
    context.stroke()
  }
  context.globalAlpha = 1
}

function drawRings(
  context: CanvasRenderingContext2D,
  rings: readonly RingDrawCommand[],
): void {
  context.lineWidth = 1
  for (const ring of rings) {
    context.setLineDash(ring.dashed ? [2, 2] : [])
    context.globalAlpha = ring.opacity
    context.strokeStyle = ring.color
    context.beginPath()
    context.arc(ring.x, ring.y, Math.max(0, ring.radius), 0, Math.PI * 2)
    context.stroke()
  }
  context.setLineDash([])
  context.globalAlpha = 1
}

function drawNodes(
  context: CanvasRenderingContext2D,
  nodes: readonly NodeDrawCommand[],
  font: string,
): void {
  for (const node of nodes) {
    context.globalAlpha = node.opacity
    context.beginPath()
    context.arc(node.x, node.y, Math.max(0, node.radius), 0, Math.PI * 2)
    context.fillStyle = node.fill
    context.fill()
    context.lineWidth = node.strokeWidth
    context.strokeStyle = node.strokeColor
    context.stroke()
  }
  context.globalAlpha = 1

  const aggregated = nodes.filter((node) => node.aggregateCount > 1)
  if (aggregated.length === 0) return
  // 计数用节点自己的描边色：它按构造就与填充色分属明暗两侧。
  context.font = font
  context.textAlign = 'center'
  context.textBaseline = 'middle'
  for (const node of aggregated) {
    context.fillStyle = node.strokeColor
    context.fillText(String(node.aggregateCount), node.x, node.y)
  }
  context.textAlign = 'start'
  context.textBaseline = 'alphabetic'
}

/**
 * 键盘焦点环画成「背景色内环 + 强调色外环」的双环。
 *
 * 单色环无法同时保证与节点填充色和与画布底色的对比度：焦点可能落在与强调色
 * 相近的节点上。两个相邻且明暗相反的环里必有一个满足 3:1，这是 WCAG 2.2
 * 「焦点外观」的常规做法。两种颜色都来自 Scene，渲染层没有自己挑颜色。
 */
function drawFocus(
  context: CanvasRenderingContext2D,
  focus: readonly FocusDrawCommand[],
  background: string,
): void {
  for (const ring of focus) {
    const radius = Math.max(0, ring.radius)
    context.globalAlpha = ring.opacity
    if (background !== 'transparent') {
      context.strokeStyle = background
      context.lineWidth = ring.strokeWidth
      context.beginPath()
      context.arc(ring.x, ring.y, radius, 0, Math.PI * 2)
      context.stroke()
    }
    context.strokeStyle = ring.color
    context.lineWidth = ring.strokeWidth
    context.beginPath()
    context.arc(ring.x, ring.y, radius + ring.strokeWidth, 0, Math.PI * 2)
    context.stroke()
  }
  context.globalAlpha = 1
}

function drawLabels(
  context: CanvasRenderingContext2D,
  labels: readonly LabelDrawCommand[],
): void {
  let font = ''
  for (const label of labels) {
    if (label.font !== font) {
      font = label.font
      context.font = font
    }
    context.globalAlpha = label.opacity
    const width = context.measureText(label.text).width
    context.fillStyle = label.background
    context.fillRect(label.x - 3, label.y - 12, width + 6, 15)
    context.fillStyle = label.color
    context.fillText(label.text, label.x, label.y)
  }
  context.globalAlpha = 1
}

export function createCanvas2DRenderer(
  options: Canvas2DRendererOptions = {},
): GraphRenderer {
  const createContext = options.createContext ?? defaultCreateContext
  const aggregateFont = options.aggregateFont ?? defaultAggregateFont
  let element: HTMLCanvasElement | null = null
  let context: CanvasRenderingContext2D | null = null
  let width = 0
  let height = 0
  let devicePixelRatio = 1

  return {
    mount(canvas: HTMLCanvasElement): void {
      element = canvas
      context = createContext(canvas)
    },

    resize(nextWidth: number, nextHeight: number, ratio: number): void {
      width = Math.max(0, nextWidth)
      height = Math.max(0, nextHeight)
      devicePixelRatio = ratio > 0 ? ratio : 1
      if (element === null) return
      element.width = Math.max(1, Math.floor(width * devicePixelRatio))
      element.height = Math.max(1, Math.floor(height * devicePixelRatio))
    },

    render(scene: Scene): void {
      if (context === null || width <= 0 || height <= 0) return
      context.save()
      context.setTransform(
        devicePixelRatio, 0, 0, devicePixelRatio, 0, 0,
      )
      context.clearRect(0, 0, width, height)
      if (scene.background !== 'transparent') {
        context.fillStyle = scene.background
        context.fillRect(0, 0, width, height)
      }
      context.lineCap = 'round'
      // 顺序即遮挡关系：边在最底，标签在最顶，与 flattenScene 一致。
      drawEdges(context, scene.edges)
      drawRings(context, scene.rings)
      drawNodes(context, scene.nodes, aggregateFont())
      drawFocus(context, scene.focus, scene.background)
      drawLabels(context, scene.labels)
      context.restore()
    },

    dispose(): void {
      element = null
      context = null
      width = 0
      height = 0
    },
  }
}
