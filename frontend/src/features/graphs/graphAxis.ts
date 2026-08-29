/**
 * 兼容层：着色轴与快照构成已迁至 `src/components/graph/model/axis.ts`。
 * 详见 graphModel.ts 顶部说明。
 */

export {
  buildGraphAxisLegend,
  buildSnapshotComposition,
  graphAxisLabel,
  graphAxisTokenIndex,
  graphAxisValue,
  graphAxisValues,
  jobLevelLabels,
  skillCategoryLabels,
  snapshotTechnologyLimit,
} from '../../components/graph/model/index.ts'

export type {
  GraphAxisLegendItem,
  GraphExplorerView,
  SnapshotComposition,
  SnapshotCompositionOptions,
  SnapshotDistribution,
  SnapshotDistributionItem,
} from '../../components/graph/model/index.ts'
