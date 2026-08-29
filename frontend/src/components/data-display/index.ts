/**
 * 看板展示原语。
 *
 * 这些组件原本长在 `features/dashboard-panorama/DashboardPanoramaPage.tsx` 里，
 * 抽出来是为了让「岗位动态」与「发现岗位记录」两页复用同一套面板、漏斗、堆叠条
 * 与图表，而不是各画一遍。行为与样式都是原样搬迁，没有重构。
 */

export {
  EM_DASH,
  formatDateTime,
  formatDayLabel,
  formatFraction,
  formatInteger,
  formatPercent,
  formatScore,
  hasComputableRatio,
  textOrDash,
  type FractionLike,
} from './formatting.ts'

export {
  describeApiError,
  usePanel,
  type PanelResource,
  type PanelStatus,
} from './usePanel.ts'

export {
  Panel,
  PanelNotice,
  StatusPill,
  type PanelProps,
  type StatusTone,
} from './Panel.tsx'

export {
  BarRow,
  FunnelRow,
  StackedBar,
  type StackSegment,
} from './Charts.tsx'

export {
  TimeSeriesChart,
  type TimeSeriesBucket,
  type TimeSeriesTrack,
} from './TimeSeriesChart.tsx'
