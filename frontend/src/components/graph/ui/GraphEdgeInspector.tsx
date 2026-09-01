/**
 * 关系检查器。图上一条线只有粗细和透明度两个通道，权重与置信度在这里才有名字。
 */

import { X } from 'lucide-react'
import type { ReactNode, Ref } from 'react'

import { readCount, readNumber, readStringList } from '../model/index.ts'
import type { GraphViewEdge, GraphViewNode } from '../model/index.ts'
import { useUiLanguage } from '../../../i18n/uiLanguage'

export type GraphEdgeInspectorProps = {
  edge: GraphViewEdge
  nodeById: ReadonlyMap<string, GraphViewNode>
  relationLabel: (relType: string) => string
  kindLabel: (node: GraphViewNode) => string
  onOpenNode: (nodeId: string) => void
  onClose: () => void
  panelRef: Ref<HTMLElement>
}

const missing = '—'

function metrics(edge: GraphViewEdge, english: boolean): { label: string; value: string }[] {
  const weight = readNumber(edge.properties, ['weight'])
  const confidence = readNumber(edge.properties, ['confidence'])
  const evidence = readCount(edge.properties, ['evidence_count'])
    ?? readStringList(edge.properties, ['evidence_ids']).length
  return [
    { label: english ? 'Weight' : '权重', value: weight === null ? missing : weight.toFixed(2) },
    { label: english ? 'Confidence' : '置信度', value: confidence === null ? missing : confidence.toFixed(2) },
    { label: english ? 'Evidence' : '证据数', value: String(evidence) },
  ]
}

export function GraphEdgeInspector({
  edge,
  nodeById,
  relationLabel,
  kindLabel,
  onOpenNode,
  onClose,
  panelRef,
}: GraphEdgeInspectorProps): ReactNode {
  const { english, text } = useUiLanguage()
  return (
    <aside
      className="graph-canvas__inspector"
      aria-labelledby="graph-edge-inspector-title"
      ref={panelRef}
      tabIndex={-1}
    >
      <header>
        <div>
          <p>{text('关系', 'Relation')}</p>
          <h4 id="graph-edge-inspector-title">{relationLabel(edge.relType)}</h4>
        </div>
        <button type="button" aria-label={text('关闭关系详情', 'Close relation details')} onClick={onClose}>
          <X size={16} aria-hidden="true" />
        </button>
      </header>

      <p className="graph-canvas__edge-route">
        {nodeById.get(edge.source)?.label ?? edge.source}
        {' → '}
        {nodeById.get(edge.target)?.label ?? edge.target}
      </p>

      <dl>
        {metrics(edge, english).map((item) => (
          <div key={item.label}>
            <dt>{item.label}</dt>
            <dd>{item.value}</dd>
          </div>
        ))}
      </dl>

      <section>
        <h5>{text('关系节点', 'Related nodes')}</h5>
        <ul>
          {[edge.source, edge.target].map((nodeId) => {
            const node = nodeById.get(nodeId)
            return (
              <li key={nodeId}>
                <button type="button" onClick={() => onOpenNode(nodeId)}>
                  {node ? `${kindLabel(node)} · ${node.label}` : text('未知节点', 'Unknown node')}
                </button>
              </li>
            )
          })}
        </ul>
      </section>
    </aside>
  )
}
