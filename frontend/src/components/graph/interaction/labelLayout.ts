/**
 * 标签避让：屏幕空间网格分桶。
 *
 * 旧实现把已放置的标签堆在一个数组里，每个新标签都对整个数组做线性扫描
 * （`graphLabelBoxesOverlap` 里的 `existing.some(...)`），于是放 L 个标签是 O(L²)。
 * 1000 个节点全部想显示标签时就是 50 万次矩形相交判断，全在绘制帧里。
 *
 * 这里改成网格分桶：格子边长取标签的平均宽高，一个标签只覆盖常数个格子，
 * 碰撞检测只查这几个格子里的标签，总复杂度降到 O(L)（排序另计 O(L log L)）。
 */

export type LabelBox = {
  left: number
  top: number
  right: number
  bottom: number
}

export type LabelCandidate = {
  id: string
  /** 文本左边缘的屏幕 x。 */
  x: number
  /** 文本基线的屏幕 y。 */
  y: number
  text: string
  width: number
  height: number
  /** 越大越优先占位；同分时按候选顺序稳定排列。 */
  priority: number
  /** 选中、搜索命中、悬停的标签必须出现，允许压过已放置的标签。 */
  force: boolean
}

export type PlacedLabel = {
  id: string
  x: number
  y: number
  text: string
  box: LabelBox
}

export type LabelLayoutResult = {
  placed: PlacedLabel[]
  /** 因碰撞、预算或越界而未放置的候选数。 */
  droppedCount: number
}

export type LabelLayoutOptions = {
  /** 最多放置多少个标签；PERFORMANCE_BUDGET.md 的 M/L 档为 48。 */
  budget?: number
  /** 标签之间额外的呼吸间隙，单位像素。 */
  gap?: number
  /** 视口尺寸；完全落在视口外的标签直接丢弃。 */
  width?: number
  height?: number
  /** 网格格子边长；缺省时按候选集的平均宽高推导。 */
  cellWidth?: number
  cellHeight?: number
}

export const defaultLabelHeight = 16
const boxPadding = 3

/**
 * 不依赖 Canvas 的宽度估算。CJK 按字宽约等于字号计，拉丁字符按 0.56 em 计。
 * 真实测量（measureText）可用时由调用方传入，这里只保证无 DOM 环境也能排版。
 */
export function estimateLabelWidth(text: string, fontSize = 11): number {
  let width = 0
  for (const character of text) {
    const code = character.codePointAt(0) ?? 0
    const wide = code > 0x2e7f
    width += wide ? fontSize : fontSize * 0.56
  }
  return Math.ceil(width)
}

export function labelBoxAt(
  x: number,
  y: number,
  width: number,
  height: number = defaultLabelHeight,
): LabelBox {
  return {
    left: x - boxPadding,
    right: x + width + boxPadding,
    top: y - height + 1,
    bottom: y + boxPadding,
  }
}

function boxesOverlap(a: LabelBox, b: LabelBox, gap: number): boolean {
  return a.left < b.right + gap
    && a.right + gap > b.left
    && a.top < b.bottom + gap
    && a.bottom + gap > b.top
}

type Cell = { col: number; row: number }

function cellKey(cell: Cell): string {
  return `${cell.col}:${cell.row}`
}

/**
 * 网格索引。桶内存的是已放置标签的包围盒，查询只覆盖候选盒压到的格子。
 */
export type LabelGrid = {
  cellWidth: number
  cellHeight: number
  /** 与已放置标签是否碰撞。 */
  collides(box: LabelBox, gap: number): boolean
  insert(box: LabelBox): void
  /** 已占用的格子数，供测试断言分桶确实生效。 */
  cellCount(): number
}

export function createLabelGrid(
  cellWidth: number,
  cellHeight: number,
): LabelGrid {
  const safeWidth = Math.max(1, cellWidth)
  const safeHeight = Math.max(1, cellHeight)
  const buckets = new Map<string, LabelBox[]>()

  function cellsFor(box: LabelBox, gap: number): Cell[] {
    const minCol = Math.floor((box.left - gap) / safeWidth)
    const maxCol = Math.floor((box.right + gap) / safeWidth)
    const minRow = Math.floor((box.top - gap) / safeHeight)
    const maxRow = Math.floor((box.bottom + gap) / safeHeight)
    const cells: Cell[] = []
    for (let col = minCol; col <= maxCol; col += 1) {
      for (let row = minRow; row <= maxRow; row += 1) {
        cells.push({ col, row })
      }
    }
    return cells
  }

  return {
    cellWidth: safeWidth,
    cellHeight: safeHeight,
    collides(box: LabelBox, gap: number): boolean {
      for (const cell of cellsFor(box, gap)) {
        const bucket = buckets.get(cellKey(cell))
        if (bucket === undefined) continue
        for (const existing of bucket) {
          if (boxesOverlap(box, existing, gap)) return true
        }
      }
      return false
    },
    insert(box: LabelBox): void {
      for (const cell of cellsFor(box, 0)) {
        const key = cellKey(cell)
        const bucket = buckets.get(key)
        if (bucket === undefined) buckets.set(key, [box])
        else bucket.push(box)
      }
    },
    cellCount(): number {
      return buckets.size
    },
  }
}

function averageSize(candidates: readonly LabelCandidate[]): {
  width: number
  height: number
} {
  if (candidates.length === 0) {
    return { width: 80, height: defaultLabelHeight }
  }
  let totalWidth = 0
  let totalHeight = 0
  for (const candidate of candidates) {
    totalWidth += candidate.width
    totalHeight += candidate.height
  }
  return {
    width: Math.max(16, totalWidth / candidates.length),
    height: Math.max(8, totalHeight / candidates.length),
  }
}

function isOffscreen(
  box: LabelBox,
  width: number | undefined,
  height: number | undefined,
): boolean {
  if (width === undefined || height === undefined) return false
  return box.right < 0 || box.bottom < 0 || box.left > width || box.top > height
}

/**
 * 放置标签。强制标签（选中 / 搜索命中 / 悬停）优先入场且不受碰撞否决，
 * 其余按 priority 从高到低竞争剩余空间。
 */
export function layoutLabels(
  candidates: readonly LabelCandidate[],
  options: LabelLayoutOptions = {},
): LabelLayoutResult {
  const gap = options.gap ?? 2
  const budget = options.budget ?? Number.POSITIVE_INFINITY
  const average = averageSize(candidates)
  const grid = createLabelGrid(
    options.cellWidth ?? average.width,
    options.cellHeight ?? average.height,
  )

  const ordered = candidates
    .map((candidate, index) => ({ candidate, index }))
    .sort((left, right) => {
      if (left.candidate.force !== right.candidate.force) {
        return left.candidate.force ? -1 : 1
      }
      if (left.candidate.priority !== right.candidate.priority) {
        return right.candidate.priority - left.candidate.priority
      }
      return left.index - right.index
    })

  const placed: PlacedLabel[] = []
  let droppedCount = 0

  for (const entry of ordered) {
    const candidate = entry.candidate
    if (placed.length >= budget) {
      droppedCount += 1
      continue
    }
    const box = labelBoxAt(
      candidate.x,
      candidate.y,
      candidate.width,
      candidate.height,
    )
    if (isOffscreen(box, options.width, options.height)) {
      droppedCount += 1
      continue
    }
    if (!candidate.force && grid.collides(box, gap)) {
      droppedCount += 1
      continue
    }
    grid.insert(box)
    placed.push({
      id: candidate.id,
      x: candidate.x,
      y: candidate.y,
      text: candidate.text,
      box,
    })
  }

  return { placed, droppedCount }
}
