/**
 * 表格视图：图形视图的**完整替代路径**，不是补充。
 *
 * 删掉那层假 SVG 之后，画布对屏幕阅读器只剩「一个可操作区域 + 当前焦点节点」；
 * 逐条读遍关系的职责由这张表承担，所以它必须给出图上能看到的每一项信息 ——
 * 除了起点、关系、终点，还包括图形视图用线宽和透明度编码的关系属性
 * （权重 / 置信度 / 证据数）。筛选态与图形视图一致，渐进披露只限制图形视图。
 */

import type { ReactNode } from 'react'

import { readCount, readNumber, readStringList } from '../model/index.ts'
import type { GraphViewEdge, GraphViewNode } from '../model/index.ts'
import { useUiLanguage } from '../../../i18n/uiLanguage'

export type GraphTableViewProps = {
  edges: readonly GraphViewEdge[]
  nodeById: ReadonlyMap<string, GraphViewNode>
  relationLabel: (relType: string) => string
  /** 行被选中时通知宿主，让详情面板与图形视图保持同一个选中项。 */
  onSelectEdge: (edgeId: string) => void
}

const missing = '—'

function formatRatio(value: number | null): string {
  return value === null ? missing : value.toFixed(2)
}

function evidenceCount(edge: GraphViewEdge): string {
  const explicit = readCount(edge.properties, ['evidence_count'])
  if (explicit !== null) return String(explicit)
  const ids = readStringList(edge.properties, ['evidence_ids'])
  return ids.length > 0 ? String(ids.length) : missing
}

export function GraphTableView({
  edges,
  nodeById,
  relationLabel,
  onSelectEdge,
}: GraphTableViewProps): ReactNode {
  const { text } = useUiLanguage()
  return (
    <div className="graph-canvas__table-wrap">
      <table className="graph-canvas__table">
        <caption>{text(`关系列表（${edges.length} 条）`, `Relations (${edges.length})`)}</caption>
        <colgroup>
          <col className="graph-canvas__table-col graph-canvas__table-col--source" />
          <col className="graph-canvas__table-col graph-canvas__table-col--relation" />
          <col className="graph-canvas__table-col graph-canvas__table-col--target" />
          <col className="graph-canvas__table-col graph-canvas__table-col--metric" />
          <col className="graph-canvas__table-col graph-canvas__table-col--metric" />
          <col className="graph-canvas__table-col graph-canvas__table-col--metric" />
        </colgroup>
        <thead>
          <tr>
            <th scope="col">{text('起点', 'Source')}</th>
            <th scope="col">{text('关系', 'Relation')}</th>
            <th scope="col">{text('终点', 'Target')}</th>
            <th scope="col">{text('权重', 'Weight')}</th>
            <th scope="col">{text('置信度', 'Confidence')}</th>
            <th scope="col">{text('证据数', 'Evidence')}</th>
          </tr>
        </thead>
        <tbody>
          {edges.map((edge) => (
            <tr key={edge.id}>
              <td>
                <button
                  type="button"
                  className="graph-canvas__table-link"
                  onClick={() => onSelectEdge(edge.id)}
                >
                  {nodeById.get(edge.source)?.label ?? edge.source}
                </button>
              </td>
              <td>{relationLabel(edge.relType)}</td>
              <td>{nodeById.get(edge.target)?.label ?? edge.target}</td>
              <td>{formatRatio(readNumber(edge.properties, ['weight']))}</td>
              <td>{formatRatio(readNumber(edge.properties, ['confidence']))}</td>
              <td>{evidenceCount(edge)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
