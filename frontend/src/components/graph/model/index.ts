/**
 * 图谱纯逻辑内核的唯一对外出口。
 *
 * 内核不含任何 React：输入是服务端快照或视图模型，输出是视图模型、坐标与
 * 展示模型。渲染层（GraphCanvas 及其后继）只应从这里 import。
 */

export {
  graphNodeKinds,
  type EgoLayout,
  type GraphEdgePresentation,
  type GraphFilters,
  type GraphFootprint,
  type GraphLayoutOptions,
  type GraphModel,
  type GraphNodeKind,
  type GraphPoint,
  type GraphSnapshotEdge,
  type GraphSnapshotExport,
  type GraphSnapshotNode,
  type GraphSnapshotStats,
  type GraphViewEdge,
  type GraphViewNode,
  type JsonObject,
  type JsonPrimitive,
  type JsonValue,
  type NebulaBounds,
  type ProgressiveGraph,
  type ProgressiveGraphOptions,
} from './graphTypes.ts'

export {
  nodeIdentifierKeysByKind,
  readCount,
  readNumber,
  readScalarText,
  readString,
  readStringList,
  resolveNodeIdentifier,
  type IdentifiableGraphNode,
} from './records.ts'

export {
  findJobLevelLabel,
  findSkillCategoryLabel,
  getGraphDetailLabel,
  getGraphNodeFallbackLabel,
  getGraphNodeKindLabel,
  getGraphRelationLabel,
  getJobLevelLabel,
  getSkillCategoryLabel,
  graphDetailMissingValue,
  graphNodeKindLabels,
  graphProjectionMissingValue,
  graphRelationLabels,
  graphStrings,
  jobLevelLabels,
  jobLevelOrder,
  skillCategoryLabels,
  skillCategoryOrder,
  type GraphDetailLabelKey,
  type GraphRelationType,
  type GraphStrings,
  type JobLevelCode,
  type SkillCategoryCode,
} from './strings.zh.ts'

export { buildGraphModel, summariseGraph } from './buildGraphModel.ts'
export { applyGraphFilters, emptyGraphFilters } from './filters.ts'
export {
  buildProgressiveGraph,
  compareGraphNodes,
  progressiveDepthByKind,
} from './progressive.ts'
export { layoutLayeredGraph } from './layeredLayout.ts'
export {
  getGraphLayoutPadding,
  getNebulaBounds,
  layoutGraph,
  measureGraphFootprint,
  stableUnit,
} from './layout.ts'
export { layoutEgoGraph } from './egoLayout.ts'
export { getGraphEdgePresentation, getGraphNodeRadius } from './presentation.ts'

export { buildGraphNodeDetail, getGraphNodeDetail } from './details.ts'
export type {
  EvidenceGraphNodeDetail,
  FieldGraphNodeDetail,
  GraphNodeDetail,
  GraphNodeDetailEntry,
  JobGraphNodeDetail,
  OtherGraphNodeDetail,
  SkillGraphNodeDetail,
} from './detailTypes.ts'

export {
  buildGraphAxisLegend,
  buildSnapshotComposition,
  graphAxisLabel,
  graphAxisTokenIndex,
  graphAxisValue,
  graphAxisValues,
  snapshotTechnologyLimit,
  type GraphAxisLegendItem,
  type GraphExplorerView,
  type SnapshotComposition,
  type SnapshotCompositionOptions,
  type SnapshotDistribution,
  type SnapshotDistributionItem,
} from './axis.ts'
