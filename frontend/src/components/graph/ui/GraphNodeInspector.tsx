/**
 * 节点检查器。图形视图之外的第二条完整信息路径：一个节点在图上被编码成的
 * 一切（类型、着色轴取值、度数、邻居）在这里都以文本给出。
 */

import { X } from 'lucide-react'
import type { ReactNode, Ref } from 'react'

import type {
  GraphNodeDetail,
  GraphViewEdge,
  GraphViewNode,
} from '../model/index.ts'
import { useUiLanguage } from '../../../i18n/uiLanguage'
import { GraphInspectorActions } from './GraphInspectorActions'
import { GraphInspectorRelations } from './GraphInspectorRelations'

export type GraphNodeInspectorProps = {
  node: GraphViewNode
  detail: GraphNodeDetail
  kindLabel: string
  /** 与该节点相连的全部关系（取自完整模型，不受筛选影响）。 */
  edges: readonly GraphViewEdge[]
  nodeById: ReadonlyMap<string, GraphViewNode>
  relationLabel: (relType: string) => string
  neighborsActionLabel: string
  pivotAction: { label: string; isExpanded: boolean } | null
  onLocate: () => void
  onShowOnlyNeighbors: () => void
  onTogglePivot: () => void
  onOpenNode: (nodeId: string) => void
  /** 返回 true 表示宿主接管了路由，链接自身的跳转要被阻止。 */
  onDrillDown: (() => boolean) | null
  /**
   * 离开图谱的那一跳，由调用方注入。
   *
   * 这个组件是 `components/graph/ui` 下的通用件，不认识 `/app/resources/jobs`
   * 这种产品路由——把它写进来，通用件就绑死在一套 IA 上了。调用方（features 侧）
   * 拿着 detail 里的业务 ID 自己生成链接并塞进来。
   */
  outboundLink?: ReactNode
  onClose: () => void
  panelRef: Ref<HTMLElement>
}

/** 标题及头部已显示的事实不重复，其他类型的原始属性全部保留。 */
function InspectorFacts({ detail }: { detail: GraphNodeDetail }): ReactNode {
  const { text } = useUiLanguage()
  const entries = detail.entries.filter((entry) => (
    !(entry.key === 'name' && entry.value === detail.title)
    && !(detail.kind === 'Job' && ['level', 'confidence'].includes(entry.key))
  ))
  if (entries.length === 0) return null
  return (
    <section aria-label={text('基本信息', 'Basic information')}>
      <dl className="graph-node-inspector__facts">
        {entries.map((entry) => (
          <div key={entry.key}><dt>{entry.label}</dt><dd>{entry.value}</dd></div>
        ))}
      </dl>
    </section>
  )
}

export function GraphNodeInspector(props: GraphNodeInspectorProps): ReactNode {
  const { node, detail, kindLabel, edges, nodeById, relationLabel, onOpenNode,
    outboundLink, onClose, panelRef } = props
  const { text } = useUiLanguage()
  const headlineFacts = detail.kind === 'Job'
    ? detail.entries.filter((entry) => ['level', 'confidence'].includes(entry.key))
    : []
  return (
    <aside
      className="graph-canvas__inspector graph-node-inspector"
      aria-labelledby="graph-node-inspector-title"
      ref={panelRef}
      tabIndex={-1}
    >
      <div className="graph-node-inspector__top">
        <header>
          <div>
            <p>{kindLabel}</p>
            <h4 id="graph-node-inspector-title">
              {detail.kind === 'Evidence' ? text('证据详情', 'Evidence details') : detail.title}
            </h4>
          </div>
          <button type="button" aria-label={text('关闭节点详情', 'Close node details')} onClick={onClose}>
            <X size={16} aria-hidden="true" />
          </button>
        </header>
        {headlineFacts.length > 0 && (
          <div className="graph-node-inspector__meta">
            {headlineFacts.map((entry) => (
              <span key={entry.key}><span>{entry.label}</span><strong>{entry.value}</strong></span>
            ))}
          </div>
        )}
        <GraphInspectorActions key={node.id} {...props} />
      </div>
      <div className="graph-node-inspector__body" key={node.id}>
        <InspectorFacts detail={detail} />
        {detail.kind === 'Evidence' && (
          <section className="graph-canvas__evidence-detail">
            <h5>{text('完整证据', 'Full evidence')}</h5>
            <p>{detail.text}</p>
          </section>
        )}
        <GraphInspectorRelations
          nodeId={node.id} edges={edges} nodeById={nodeById}
          relationLabel={relationLabel} onOpenNode={onOpenNode}
        />
      </div>
      {outboundLink && (
        <footer className="graph-node-inspector__footer">
          {outboundLink}<span>{text('离开图谱', 'Leaves graph')}</span>
        </footer>
      )}
    </aside>
  )
}
