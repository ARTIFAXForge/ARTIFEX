/**
 * 节点检查器。图形视图之外的第二条完整信息路径：一个节点在图上被编码成的
 * 一切（类型、着色轴取值、度数、邻居）在这里都以文本给出。
 */

import { Network, Target, X } from 'lucide-react'
import type { ReactNode, Ref } from 'react'

import type {
  GraphNodeDetail,
  GraphViewEdge,
  GraphViewNode,
} from '../model/index.ts'
import { useUiLanguage } from '../../../i18n/uiLanguage'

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

/**
 * 图谱内下钻。它和出站链接必须在文案与图标上分得开：这里是 Network 图标 +
 * 「在图谱中下钻」，点完仍然在图谱里；出站是 ExternalLink 图标 + aria-label
 * 后缀「（离开图谱）」。旧实现把这条下钻链接标成「打开岗位详情」，用户点完
 * 还在图谱里，而通往真正岗位详情页的路整个不存在。
 */
function DrillDownLink({
  href,
  label,
  onDrillDown,
}: {
  href: string
  label: string
  onDrillDown: (() => boolean) | null
}): ReactNode {
  return (
    <a
      className="graph-canvas__detail-link"
      href={href}
      onClick={(event) => {
        if (onDrillDown?.()) event.preventDefault()
      }}
    >
      <Network size={13} aria-hidden="true" /> {label}
    </a>
  )
}

export function GraphNodeInspector({
  node,
  detail,
  kindLabel,
  edges,
  nodeById,
  relationLabel,
  neighborsActionLabel,
  pivotAction,
  onLocate,
  onShowOnlyNeighbors,
  onTogglePivot,
  onOpenNode,
  onDrillDown,
  outboundLink,
  onClose,
  panelRef,
}: GraphNodeInspectorProps): ReactNode {
  const { text } = useUiLanguage()
  return (
    <aside
      className="graph-canvas__inspector"
      aria-labelledby="graph-node-inspector-title"
      ref={panelRef}
      tabIndex={-1}
    >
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

      <div className="graph-canvas__detail-actions">
        <button type="button" onClick={onLocate}>{text('定位节点', 'Locate node')}</button>
        <button type="button" onClick={onShowOnlyNeighbors}>
          {neighborsActionLabel}
        </button>
      </div>

      {pivotAction !== null && (
        <button
          type="button"
          className="graph-canvas__pivot-action"
          aria-expanded={pivotAction.isExpanded}
          onClick={onTogglePivot}
        >
          <Target size={13} aria-hidden="true" /> {pivotAction.label}
        </button>
      )}

      {detail.kind === 'Job' && detail.jobHref !== null && (
        <DrillDownLink
          href={detail.jobHref}
          label={text('在图谱中下钻', 'Explore in graph')}
          onDrillDown={onDrillDown}
        />
      )}

      {detail.kind === 'Field' && detail.fieldHref !== null && (
        <DrillDownLink
          href={detail.fieldHref}
          label={text('下钻到该领域', 'Explore this field')}
          onDrillDown={onDrillDown}
        />
      )}

      {outboundLink}

      {detail.kind === 'Evidence' && (
        <section className="graph-canvas__evidence-detail">
          <h5>{text('完整证据', 'Full evidence')}</h5>
          <p>{detail.text}</p>
        </section>
      )}

      <dl>
        {detail.entries.map((item) => (
          <div key={item.key}>
            <dt>{item.label}</dt>
            <dd>{item.value}</dd>
          </div>
        ))}
      </dl>

      <section>
        <h5>{text('关系', 'Relations')} ({edges.length})</h5>
        {edges.length > 0 ? (
          <ul>
            {edges.map((edge) => {
              const isOutgoing = edge.source === node.id
              const otherId = isOutgoing ? edge.target : edge.source
              return (
                <li key={edge.id}>
                  <span aria-hidden="true">{isOutgoing ? '→' : '←'}</span>
                  <strong>{relationLabel(edge.relType)}</strong>
                  <button type="button" onClick={() => onOpenNode(otherId)}>
                    {nodeById.get(otherId)?.label ?? otherId}
                  </button>
                </li>
              )
            })}
          </ul>
        ) : (
          <p>{text('当前节点没有关联关系。', 'This node has no relations.')}</p>
        )}
      </section>
    </aside>
  )
}
