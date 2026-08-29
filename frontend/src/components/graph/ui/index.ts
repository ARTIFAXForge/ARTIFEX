/**
 * 图谱通用界面件的出口。
 *
 * 这些块从 GraphCanvas 里拆出来，供 dashboard-panorama、agent-workbench 等
 * 后续宿主复用：它们只认视图模型与回调，不认识任何一个页面的路由或数据源。
 */

export { GraphStage, type GraphStageProps } from './GraphStage.tsx'

export {
  createGraphStageEngine,
  type GraphStageEngine,
  type GraphStageEngineOptions,
  type StageInput,
  type StageNode,
} from './graphStageEngine.ts'

export {
  GraphToolbar,
  type GraphDisclosureMode,
  type GraphToolbarProps,
  type GraphToolbarSummary,
  type GraphViewMode,
} from './GraphToolbar.tsx'

export {
  GraphFilterDock,
  type GraphFilterDockProps,
  type GraphFilterGroup,
  type GraphFilterMenuKey,
  type GraphFilterOption,
} from './GraphFilterDock.tsx'

export { GraphLegend, type GraphLegendItem, type GraphLegendProps } from './GraphLegend.tsx'

export { GraphPivotBar, type GraphPivotBarProps } from './GraphPivotBar.tsx'

export {
  GraphNodeInspector,
  type GraphNodeInspectorProps,
} from './GraphNodeInspector.tsx'

export {
  GraphEdgeInspector,
  type GraphEdgeInspectorProps,
} from './GraphEdgeInspector.tsx'

export { GraphTableView, type GraphTableViewProps } from './GraphTableView.tsx'
