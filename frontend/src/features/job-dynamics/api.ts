/**
 * 岗位动态页的数据层。
 *
 * 全部复用已有的适配器，不新建第二套 fetch：`/dashboard/*` 走
 * `features/dashboard-panorama/api.ts`，来源下拉走 `features/data-sources/api.ts`，
 * 明细流走 `features/discovery-records/api.ts`。这里只做转出，让页面有一个
 * 单一入口，同时把「这一页到底打了哪些接口」写在一个地方。
 */

export {
  getDashboardDynamics,
  getDashboardPostingTrend,
  getDashboardRoleGrowth,
  getDashboardRoleGrowthBySource,
  getPanoramaOverview,
  type GetDashboardDynamicsOptions,
  type GetDashboardPostingTrendOptions,
  type GetDashboardRoleGrowthBySourceOptions,
  type GetDashboardRoleGrowthOptions,
  type PanoramaOverviewData,
  type PanoramaScopeFilters,
  type TimeWindow,
} from '../dashboard-panorama/api.ts'

export type {
  DashboardPostingTrendBucket,
  DashboardPostingTrendData,
  DashboardRoleGrowthBySourceData,
  DashboardRoleGrowthSourceCell,
  DashboardSourceCoverage,
  PostingTimeBasis,
} from './types.ts'

export type {
  DashboardDynamicsBucket,
  DashboardDynamicsData,
  DashboardRoleGrowthData,
  DashboardRoleGrowthItem,
  RoleGrowthTrend,
} from '../dashboard-panorama/types.ts'

export {
  getAllDataSources,
  type DataSource,
} from '../data-sources/api.ts'

export {
  getDiscoveryRecords,
  type DiscoveryRecord,
  type DiscoveryRecordPage,
  type DiscoveryRecordStatus,
  type GetDiscoveryRecordsOptions,
} from '../discovery-records/api.ts'
