/**
 * 兼容层：图谱纯逻辑内核已迁至 `src/components/graph/model`。
 *
 * 这里只做转发，不再包含任何实现。新代码请直接
 * `import { ... } from '../../components/graph/model'`；本文件会在
 * GraphCanvas / GraphsPage / GraphExplorer 的 import 逐个改完后删除。
 */

export {
  applyGraphFilters,
  buildGraphModel,
  buildProgressiveGraph,
  emptyGraphFilters,
  getGraphEdgePresentation,
  getGraphNodeRadius,
  getGraphRelationLabel,
  getNebulaBounds,
  graphNodeKindLabels,
  graphNodeKinds,
  graphRelationLabels,
  layoutEgoGraph,
  layoutGraph,
  layoutLayeredGraph,
  measureGraphFootprint,
  summariseGraph,
} from '../../components/graph/model/index.ts'

export type {
  EgoLayout,
  GraphEdgePresentation,
  GraphFilters,
  GraphFootprint,
  GraphLayoutOptions,
  GraphModel,
  GraphNodeKind,
  GraphPoint,
  GraphViewEdge,
  GraphViewNode,
  NebulaBounds,
  ProgressiveGraph,
  ProgressiveGraphOptions,
} from '../../components/graph/model/index.ts'
