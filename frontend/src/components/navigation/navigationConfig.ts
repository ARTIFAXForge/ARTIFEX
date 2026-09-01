import type { WorkspaceRole } from '../../features/auth/api'
// A value import, so the extension is required by the Node test runner.
import {
  roleHasPermission,
  type Permission,
  type WorkspacePermissionOverrides,
} from '../../features/auth/permissions.ts'
import type { NavigationIconName } from './NavigationIcon'

export type WorkspaceSection =
  | 'dashboard'
  | 'agent'
  | 'data-sources'
  | 'imports'
  | 'parse'
  | 'resumes'
  | 'matching'
  | 'talent'
  | 'jobs'
  | 'fields'
  | 'skills'
  | 'extraction-runs'
  | 'discovery-records'
  | 'evaluation'
  | 'graphs'
  | 'audit'
  | 'preferences'
  | 'settings'

export type NavigationItem = {
  id: string
  label: string
  description: string
  icon: NavigationIconName
  status: 'available' | 'planned'
  badge?: string
  section?: WorkspaceSection
  /**
   * The permission the server requires to read this section at all. Sections
   * every role can read leave it undefined; the server remains the authority
   * either way. Listing it here keeps the rail, the global panel and the route
   * guard from drifting apart.
   */
  permission?: Permission
}

export type NavigationGroup = {
  id: string
  /**
   * 没有标题的组渲染成置顶的平铺区（不带分组头、不可折叠），用来放常驻入口。
   * 这样导航自然分成两层：上面是「随时都要进的地方」，下面是按业务链路分的组。
   */
  label?: string
  /** Render this group in the rail's always-visible area above object workflows. */
  pinned?: boolean
  placement?: 'main' | 'utility'
  items: NavigationItem[]
}

export const workspaceSectionLabels: Record<WorkspaceSection, string> = {
  dashboard: '工作区概览',
  agent: 'Agent 工作台',
  'data-sources': '数据源',
  imports: '导入运行',
  parse: '简历解析',
  resumes: '解析记录',
  matching: '人岗匹配',
  talent: '人才库',
  jobs: '岗位库',
  fields: '领域字典',
  skills: '技能库',
  'extraction-runs': '抽取记录',
  evaluation: '评测',
  'discovery-records': '发现岗位记录',
  graphs: '能力图谱',
  audit: '审计记录',
  preferences: '个人偏好',
  settings: '工作区管理',
}

export const workspaceSectionLabelsEn: Record<WorkspaceSection, string> = {
  dashboard: 'Workspace overview',
  agent: 'Agent workspace',
  'data-sources': 'Data sources',
  imports: 'Import runs',
  parse: 'Resume parsing',
  resumes: 'Parse records',
  matching: 'Job matching',
  talent: 'Talent pool',
  jobs: 'Job catalog',
  fields: 'Domain dictionary',
  skills: 'Skills catalog',
  'extraction-runs': 'Extraction runs',
  'discovery-records': 'Discovery records',
  evaluation: 'Evaluation',
  graphs: 'Capability graphs',
  audit: 'Audit log',
  preferences: 'Preferences',
  settings: 'Workspace admin',
}

export const workspaceSectionDescriptionsEn: Record<WorkspaceSection, string> = {
  dashboard: 'Review live status and enter job, candidate, or governance workflows',
  agent: 'Start and supervise Agent runs in the job-research workflow',
  'data-sources': 'Manage job data sources, licensing, and trust levels',
  imports: 'Track import progress, inspect item errors, and retry failures',
  parse: 'Upload resumes, monitor parsing, review fields, and confirm ingestion',
  resumes: 'Review read-only parsed records, versions, evidence, and archive state',
  matching: 'Diagnose job fit, capability gaps, and development plans',
  talent: 'Search candidate profiles, inspect evidence, and start match diagnostics',
  jobs: 'Review, create, and update job versions',
  fields: 'Manage occupation-field codes and publication status',
  skills: 'Manage skills, aliases, and merge relationships',
  'extraction-runs': 'Inspect structured extraction status, duration, and model information',
  'discovery-records': 'Review changes, duration, and resource use for each discovery run',
  evaluation: 'Run deterministic evaluations and inspect metrics, thresholds, and failures',
  graphs: 'Explore job and field graphs and manage snapshots',
  audit: 'Trace important changes by resource',
  preferences: 'Manage personal appearance and language preferences',
  settings: 'Manage members, invitations, invite codes, and API keys',
}

export const navigationGroupLabelsEn: Record<string, string> = {
  'job-workflow': 'Job workflows',
  'candidate-workflow': 'Candidate workflows',
  governance: 'Standards and governance',
  'agent-capability': 'Collaboration',
  'workspace-utility': 'Workspace',
}

export const workspaceSectionGroups: Record<WorkspaceSection, string> = {
  dashboard: '工作区',
  agent: '协作能力',
  'data-sources': '岗位',
  imports: '岗位',
  jobs: '岗位',
  graphs: '岗位',
  parse: '候选人',
  resumes: '候选人',
  matching: '候选人',
  talent: '候选人',
  fields: '治理',
  skills: '治理',
  'extraction-runs': '治理',
  evaluation: '治理',
  'discovery-records': '治理',
  audit: '治理',
  preferences: '个人',
  settings: '工作区',
}

export const workspaceSectionGroupsEn: Record<WorkspaceSection, string> = {
  dashboard: 'Workspace',
  agent: 'Collaboration',
  'data-sources': 'Jobs',
  imports: 'Jobs',
  jobs: 'Jobs',
  graphs: 'Jobs',
  parse: 'Candidates',
  resumes: 'Candidates',
  matching: 'Candidates',
  talent: 'Candidates',
  fields: 'Governance',
  skills: 'Governance',
  'extraction-runs': 'Governance',
  evaluation: 'Governance',
  'discovery-records': 'Governance',
  audit: 'Governance',
  preferences: 'Personal',
  settings: 'Workspace',
}

/*
 * 导航按用户实际操作的对象组织，而不是按系统实现层或 Agent 能力组织。
 *
 * 岗位线遵循：
 *   选择数据源 → 提交 JD → 查看导入状态与条目 → 处理失败 → 查看岗位
 *   → 核验证据 → 查看图谱。
 * 候选人线遵循：简历解析 → 人岗匹配。
 * 领域、技能与审计是横向治理能力。
 *
 * Agent 只是一种介入这些对象工作流的方式。当前运行端只能使用固定的
 * job_research v1，工作流目录、真实上下文选择和稳定会话历史仍未完成，因此它
 * 独立成组、不占据默认首页，但在工作区侧栏中固定置顶。能力边界由 Agent 页
 * 自身的说明承担，导航条目不再挂「预览」角标。
 */
export const navigationGroups: NavigationGroup[] = [
  {
    id: 'overview',
    items: [
      {
        id: 'dashboard',
        label: '工作区概览',
        description: '查看真实状态并从岗位、候选人或治理对象进入工作流',
        icon: 'dashboard',
        status: 'available',
        section: 'dashboard',
      },
    ],
  },
  {
    id: 'job-workflow',
    label: '岗位工作流',
    items: [
      {
        id: 'data-sources',
        label: '数据源',
        description: '维护岗位数据来源、许可与信任等级',
        icon: 'database',
        status: 'available',
        section: 'data-sources',
      },
      {
        id: 'imports',
        label: '导入运行',
        description: '查看导入进度、条目错误并执行重试',
        icon: 'imports',
        status: 'available',
        section: 'imports',
      },
      {
        id: 'jobs',
        label: '岗位库',
        description: '查看、创建并更新岗位版本',
        icon: 'jobs',
        status: 'available',
        section: 'jobs',
      },
      {
        id: 'graphs',
        label: '能力图谱',
        description: '读取岗位和领域图谱并治理快照',
        icon: 'graph',
        status: 'available',
        section: 'graphs',
      },
    ],
  },
  {
    id: 'candidate-workflow',
    label: '候选人工作流',
    items: [
      {
        id: 'parse',
        label: '简历解析',
        description: '批量上传并解析，成功后直接写入人才库',
        icon: 'resume',
        status: 'available',
        section: 'parse',
        // 与简历资源同权限：解析工作台读写的是同一批简历数据。
        permission: 'data.manage',
      },
      {
        id: 'matching',
        label: '人岗匹配',
        description: '诊断岗位适配度、能力差距与成长方案',
        icon: 'matching',
        status: 'available',
        section: 'matching',
        permission: 'analysis.run',
      },
      {
        id: 'talent',
        label: '人才库',
        description: '检索人才、编辑简历版本、查看技能证据并发起匹配诊断',
        icon: 'database',
        status: 'available',
        section: 'talent',
        permission: 'data.manage',
      },
      {
        id: 'resumes',
        label: '解析记录',
        description: '入库后的只读档案：历史版本、证据链与归档恢复',
        icon: 'history',
        status: 'available',
        section: 'resumes',
        // GET /resumes/{id} is guarded by data.manage, not data.read.
        permission: 'data.manage',
      },
    ],
  },
  {
    id: 'governance',
    label: '标准与治理',
    items: [
      {
        id: 'fields',
        label: '领域字典',
        description: '维护岗位领域代码与发布状态',
        icon: 'dictionary',
        status: 'available',
        section: 'fields',
      },
      {
        id: 'skills',
        label: '技能库',
        description: '管理技能、别名与合并关系',
        icon: 'quality',
        status: 'available',
        section: 'skills',
      },
      {
        id: 'discovery-records',
        label: '发现岗位记录',
        description: '查看每次岗位发现的变化、耗时与资源消耗',
        icon: 'insights',
        status: 'available',
        section: 'discovery-records',
        permission: 'data.read',
      },
      {
        id: 'extraction-runs',
        label: '抽取记录',
        description: '查看岗位结构化抽取的状态、耗时与模型信息',
        icon: 'extraction',
        status: 'available',
        section: 'extraction-runs',
        permission: 'catalog.read',
      },
      {
        id: 'evaluation',
        label: '评测',
        description: '在不可变数据集上运行确定性评测，查看指标、阈值判定与失败样例',
        icon: 'evaluation',
        status: 'available',
        section: 'evaluation',
        // 读评测集与结果是 catalog.read；发起运行是 analysis.run，由页面自己再收敛。
        permission: 'catalog.read',
      },
      {
        id: 'audit',
        label: '审计记录',
        description: '按资源追踪关键变更',
        icon: 'history',
        status: 'available',
        section: 'audit',
        permission: 'audit.read',
      },
    ],
  },
  {
    id: 'agent-capability',
    label: '协作能力',
    pinned: true,
    items: [
      {
        id: 'agent',
        label: 'Agent 工作台',
        description: '在固定岗位研究工作流内发起并监督 Agent 运行',
        icon: 'agent',
        status: 'available',
        section: 'agent',
        permission: 'agent.run',
      },
    ],
  },
  {
    id: 'workspace-utility',
    label: '工作区',
    placement: 'utility',
    items: [
      {
        id: 'settings',
        label: '工作区管理',
        description: '管理成员、邀请、邀请码与 API 密钥',
        icon: 'settings',
        status: 'available',
        section: 'settings',
        permission: 'member.manage',
      },
    ],
  },
]

export const availableNavigationItems = navigationGroups
  .flatMap((group) => group.items)
  .filter(
    (item): item is NavigationItem & { section: WorkspaceSection } =>
      item.status === 'available' && item.section !== undefined,
  )

export const navigationItemBySection = Object.fromEntries(
  availableNavigationItems.map((item) => [item.section, item]),
) as Record<WorkspaceSection, NavigationItem & { section: WorkspaceSection }>

export function canRoleReachSection(
  role: WorkspaceRole | null | undefined,
  section: WorkspaceSection,
  overrides: WorkspacePermissionOverrides = {},
): boolean {
  const permission = navigationItemBySection[section]?.permission
  return permission ? roleHasPermission(role, permission, overrides) : true
}

export function isNavigationItemVisible(
  item: NavigationItem,
  role: WorkspaceRole | null | undefined,
  overrides: WorkspacePermissionOverrides = {},
): boolean {
  return item.permission
    ? roleHasPermission(role, item.permission, overrides)
    : true
}

/**
 * Drops sections the current role cannot read, then drops groups left empty.
 * A section the server would answer 403 for is removed rather than disabled:
 * a disabled row still suggests the capability exists behind some toggle.
 */
export function getNavigationGroupsForRole(
  role: WorkspaceRole | null | undefined,
  groups: NavigationGroup[] = navigationGroups,
  overrides: WorkspacePermissionOverrides = {},
): NavigationGroup[] {
  return groups.flatMap((group) => {
    const items = group.items.filter((item) =>
      isNavigationItemVisible(item, role, overrides),
    )
    return items.length > 0 ? [{ ...group, items }] : []
  })
}
