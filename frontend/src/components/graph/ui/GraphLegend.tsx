/**
 * 着色轴图例。
 *
 * 画布按技术栈或岗位级别着色时，颜色是唯一的编码通道；没有图例的话
 * 「蓝点是什么」只能靠逐个点开节点去猜。仅在画布自己掌管着色轴切换时渲染，
 * 宿主已经在画布外画了图例（如 GraphExplorer）时不重复。
 */

import type { ReactNode } from 'react'

export type GraphLegendItem = {
  key: string
  label: string
  count: number
  /** 1..8，对应 --graph-axis-N。 */
  tokenIndex: number
}

export type GraphLegendProps = {
  title: string
  items: readonly GraphLegendItem[]
  /** 超过此数量后折叠成 details，避免图例把画布挤扁。 */
  collapseAfter?: number
}

export function GraphLegend({
  title,
  items,
  collapseAfter = 6,
}: GraphLegendProps): ReactNode {
  if (items.length === 0) return null

  return (
    <details
      className="graph-canvas__legend"
      role="group"
      aria-label={title}
      open={items.length <= collapseAfter}
    >
      <summary>{title}（{items.length}）</summary>
      <ul>
        {items.map((item) => (
          <li key={item.key}>
            <span
              className={`graph-canvas__legend-swatch is-axis-${item.tokenIndex}`}
              aria-hidden="true"
            />
            <span className="graph-canvas__legend-label">{item.label}</span>
            <span className="graph-canvas__count">{item.count}</span>
          </li>
        ))}
      </ul>
    </details>
  )
}
