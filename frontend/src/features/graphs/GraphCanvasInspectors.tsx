/**
 * 画布右侧的检查器接线。
 *
 * 通用件在 `components/graph/ui`，这里只做「本页语义 → 通用件 props」的翻译：
 * 支点按钮该显示什么文案、只看相邻是进还是退、下钻链接交不交给宿主路由。
 */

import type { ReactNode, RefObject } from 'react'

import {
  GraphEdgeInspector,
  GraphNodeInspector,
  type GraphStageEngine,
} from '../../components/graph/ui'
import {
  getGraphRelationLabel,
  graphNodeKindLabels,
  type GraphModel,
  type GraphViewEdge,
  type GraphViewNode,
} from './graphModel'
import { getGraphNodeDetail } from './graphDetails'
import { getJobsCatalogHref } from './graphLinks.ts'
import { GraphOutboundLink } from './GraphOutboundLink.tsx'
import type { GraphInteraction } from './useGraphInteraction'
import { useUiLanguage } from '../../i18n/uiLanguage'
import {
  graphNodeKindLabel,
  graphRelationLabel,
  translateGraphDisplayText,
} from './graphI18n'

export type GraphCanvasInspectorsProps = {
  model: GraphModel
  nodeById: ReadonlyMap<string, GraphViewNode>
  detailNode: GraphViewNode | null
  detailEdge: GraphViewEdge | null
  isProgressive: boolean
  activePivotId: string | null
  hiddenChildCount: number
  interaction: GraphInteraction
  engine: GraphStageEngine
  onDrillDownNode: ((node: GraphViewNode) => boolean | void) | undefined
  panelRef: RefObject<HTMLElement | null>
}

/** 检查器里那颗支点按钮的文案；不该出现时返回 null。 */
function pivotActionFor(options: {
  isProgressive: boolean
  canToggle: boolean
  isExpanded: boolean
  isPivot: boolean
  english?: boolean
}): { label: string; isExpanded: boolean } | null {
  if (options.isProgressive) {
    if (!options.canToggle) return null
    return {
      label: options.isExpanded
        ? (options.english ? 'Collapse branch' : '折叠此分支')
        : (options.english ? 'Expand next level' : '展开下一层'),
      isExpanded: options.isExpanded,
    }
  }
  if (options.isPivot) return null
  return { label: options.english ? 'Use as pivot' : '以此为支点展开', isExpanded: false }
}

export function GraphCanvasInspectors({
  model,
  nodeById,
  detailNode,
  detailEdge,
  isProgressive,
  activePivotId,
  hiddenChildCount,
  interaction,
  engine,
  onDrillDownNode,
  panelRef,
}: GraphCanvasInspectorsProps): ReactNode {
  const { english, text } = useUiLanguage()
  if (detailNode !== null) {
    const detail = getGraphNodeDetail(detailNode, model)
    const localizedDetail = {
      ...detail,
      entries: detail.entries.map((entry) => ({
        ...entry,
        label: translateGraphDisplayText(entry.label, english),
        value: translateGraphDisplayText(entry.value, english),
      })),
    }
    /*
     * 「打开岗位详情」以前指回图谱自身（`/app/graphs/.../jobs/:id`），点完还在
     * 图谱里，通往真正岗位详情页的路整个不存在。路由知识只能长在 features 这一侧：
     * href 在这里生成，通用件只负责把它摆在检查器里。
     */
    const jobCatalogHref = detail.kind === 'Job' && detail.jobId
      ? getJobsCatalogHref(detail.jobId)
      : null
    const isExpanded = interaction.expandedNodeIds.has(detailNode.id)
    const isNeighborView = activePivotId === detailNode.id && interaction.maxHops === 1
    const canToggle = hiddenChildCount > 0 || isExpanded
    return (
      <GraphNodeInspector
        node={detailNode}
        detail={localizedDetail}
        kindLabel={english ? graphNodeKindLabel(detailNode.kind, true) : graphNodeKindLabels[detailNode.kind]}
        edges={model.edges.filter(
          (edge) => edge.source === detailNode.id || edge.target === detailNode.id,
        )}
        nodeById={nodeById}
        relationLabel={(type) => english ? graphRelationLabel(type, true) : getGraphRelationLabel(type)}
        neighborsActionLabel={isNeighborView ? text('清除邻接视图', 'Clear neighbor view') : text('只看相邻', 'Show neighbors only')}
        pivotAction={pivotActionFor({
          isProgressive,
          canToggle,
          isExpanded,
          isPivot: detailNode.id === activePivotId,
          english,
        })}
        onLocate={() => engine.focusNode(detailNode.id)}
        onShowOnlyNeighbors={() => {
          interaction.showOnlyNeighbors(detailNode.id, isNeighborView)
        }}
        onTogglePivot={() => {
          interaction.togglePivot(detailNode.id, canToggle)
          interaction.closeDetail()
        }}
        onOpenNode={interaction.openDetail}
        onDrillDown={onDrillDownNode === undefined
          ? null
          : () => onDrillDownNode(detailNode) === true}
        outboundLink={jobCatalogHref === null ? undefined : (
          <GraphOutboundLink
            className="graph-canvas__detail-link"
            href={jobCatalogHref}
            label={text('打开岗位详情', 'Open job details')}
          />
        )}
        onClose={interaction.closeDetail}
        panelRef={panelRef}
      />
    )
  }

  if (detailEdge === null) return null
  return (
    <GraphEdgeInspector
      edge={detailEdge}
      nodeById={nodeById}
      relationLabel={(type) => english ? graphRelationLabel(type, true) : getGraphRelationLabel(type)}
      kindLabel={(node) => english ? graphNodeKindLabel(node.kind, true) : graphNodeKindLabels[node.kind]}
      onOpenNode={interaction.openDetail}
      onClose={interaction.closeDetail}
      panelRef={panelRef}
    />
  )
}
