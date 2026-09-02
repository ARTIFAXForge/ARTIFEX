import { ChevronRight } from 'lucide-react'
import { useState } from 'react'
import type { ReactNode } from 'react'

import { readString } from '../model/index.ts'
import type { GraphViewEdge, GraphViewNode } from '../model/index.ts'
import { useUiLanguage } from '../../../i18n/uiLanguage'

type RelationItem = { edge: GraphViewEdge; otherId: string; node: GraphViewNode | undefined }
type RelationGroup = {
  key: string; type: string; outgoing: boolean; evidence: boolean; items: RelationItem[]
}
type Props = {
  nodeId: string
  edges: readonly GraphViewEdge[]
  nodeById: ReadonlyMap<string, GraphViewNode>
  relationLabel: (type: string) => string
  onOpenNode: (nodeId: string) => void
}

function groupRelations({ nodeId, edges, nodeById }: Props): RelationGroup[] {
  const groups = new Map<string, RelationGroup>()
  for (const edge of edges) {
    const outgoing = edge.source === nodeId
    const otherId = outgoing ? edge.target : edge.source
    const node = nodeById.get(otherId)
    const evidence = node?.kind === 'Evidence'
    const key = `${edge.relType}:${outgoing}:${evidence}`
    let group = groups.get(key)
    if (!group) {
      group = { key, type: edge.relType, outgoing, evidence, items: [] }
      groups.set(key, group)
    }
    // 相同文字不代表同一来源：每条证据关系保留独立身份。
    group.items.push({ edge, otherId, node })
  }
  return [...groups.values()].sort((a, b) => Number(a.evidence) - Number(b.evidence))
}

function EvidenceGroup({ group, label, onOpenNode }: {
  group: RelationGroup; label: string; onOpenNode: Props['onOpenNode']
}): ReactNode {
  const { text } = useUiLanguage()
  const [open, setOpen] = useState(false)
  return (
    <details className="graph-node-inspector__evidence" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>
        <ChevronRight size={15} aria-hidden="true" /><span>{label}</span>
        <span className="graph-node-inspector__count">{group.items.length}</span>
      </summary>
      {open && <div className="graph-node-inspector__evidence-list">
        {group.items.map(({ edge, otherId, node }, index) => {
          const fullText = node
            ? readString(node.properties, ['text_span', 'text', 'source_text']) ?? node.label
            : otherId
          return (
            <details key={edge.id} className="graph-node-inspector__excerpt">
              <summary>
                <span className="graph-node-inspector__evidence-number">{text('证据', 'Evidence')} {index + 1}</span>
                <span className="graph-node-inspector__preview">{fullText}</span>
                <ChevronRight size={14} aria-hidden="true" />
              </summary>
              <p>{fullText}</p>
              <button type="button" onClick={() => onOpenNode(otherId)}>
                {text('查看证据详情', 'View evidence details')}<ChevronRight size={14} aria-hidden="true" />
              </button>
            </details>
          )
        })}
      </div>}
    </details>
  )
}

export function GraphInspectorRelations(props: Props): ReactNode {
  const { edges, relationLabel, onOpenNode } = props
  const { text } = useUiLanguage()
  return (
    <section className="graph-node-inspector__relations" aria-label={text('关联信息', 'Relations')}>
      <h5>{text('关联信息', 'Relations')}<span>{edges.length}</span></h5>
      {edges.length === 0 && <p>{text('当前节点没有关联关系。', 'This node has no relations.')}</p>}
      {groupRelations(props).map((group) => {
        const direction = group.outgoing ? text('出向', 'Outgoing') : text('入向', 'Incoming')
        const label = `${group.outgoing ? '→' : '←'} ${relationLabel(group.type)}`
        if (group.evidence) return <EvidenceGroup key={group.key} group={group} label={label} onOpenNode={onOpenNode} />
        return (
          <section className="graph-node-inspector__relation-group" key={group.key}
            aria-label={`${direction} · ${relationLabel(group.type)}`}>
            <h6>{label}<span>{group.items.length}</span></h6>
            <ul>
              {group.items.map(({ edge, otherId, node }) => (
                <li key={edge.id}>
                  <button type="button" onClick={() => onOpenNode(otherId)}>{node?.label ?? otherId}</button>
                </li>
              ))}
            </ul>
          </section>
        )
      })}
    </section>
  )
}
