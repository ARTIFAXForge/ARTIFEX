import type { WorkspaceRole } from '../../features/auth/api'
// A value import, so the extension is required by the Node test runner.
import {
  roleHasPermission,
  type Permission,
} from '../../features/auth/permissions.ts'
import type { NavigationIconName } from './NavigationIcon'

export type WorkspaceSection =
  | 'dashboard'
  | 'data-sources'
  | 'imports'
  | 'resumes'
  | 'resume-skill-reviews'
  | 'matching'
  | 'jobs'
  | 'fields'
  | 'skills'
  | 'graphs'
  | 'reviews'
  | 'audit'
  | 'workspace-admin'

export type NavigationItem = {
  id: string
  label: string
  description: string
  icon: NavigationIconName
  status: 'available' | 'planned'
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
  items: NavigationItem[]
}

export const workspaceSectionLabels: Record<WorkspaceSection, string> = {
  dashboard: '任务工作台',
  'data-sources': '数据源',
  imports: '导入运行',
  resumes: '简历解析',
  'resume-skill-reviews': '简历技能复核',
  matching: '人岗匹配',
  jobs: '岗位库',
  fields: '领域字典',
  skills: '技能库',
  graphs: '能力图谱',
  reviews: '审核队列',
  audit: '审计记录',
  'workspace-admin': '工作区设置',
}

export const workspaceSectionGroups: Record<WorkspaceSection, string> = {
  dashboard: '工作台',
  'data-sources': '岗位研究',
  imports: '岗位研究',
  jobs: '岗位研究',
  graphs: '岗位研究',
  resumes: '候选人',
  'resume-skill-reviews': '候选人',
  matching: '候选人',
  fields: '标准',
  skills: '标准',
  reviews: '标准',
  audit: '记录与设置',
  'workspace-admin': '记录与设置',
}

/*
 * 导航按真实业务链路组织，而不是按「数据 / 知识 / 分析 / 治理」这类抽象层级。
 *
 * docs/UI_MIGRATION_TRACKER.md §4 记录的后端流程是：
 *   选择数据源 → 提交 JD → 查看导入状态与条目 → 处理失败 → 查看岗位
 *   → 核验证据 → 查看图谱 → 创建或导出快照
 * 并明确「领域、技能、审核与审计是横向治理能力」。UI-012 / UI-013 之后又长出
 * 第二条链路：简历解析 → 简历技能复核 → 人岗匹配。
 *
 * 所以这里是两条采集链路 + 一层横向治理，而不是五个并列的抽象分组：
 *
 *   （置顶无标题）  任务工作台——任何时候都要能回来的入口
 *   岗位研究        岗位这条线，从数据源一路到图谱快照
 *   候选人          简历这条线，从解析到复核再到匹配
 *   标准与治理       两条线共用的词表、复核闸门和记录
 *
 * 旧分组把简历解析放在「数据与导入」、简历技能复核放在「治理」，同一条链路被
 * 拆到两个相隔很远的组里；「分析与提升」又只有一条，占了一个分组头。
 */
export const navigationGroups: NavigationGroup[] = [
  {
    id: 'entry',
    items: [
      {
        id: 'dashboard',
        label: '任务工作台',
        description: '从真实数据、运行或知识对象进入工作流',
        icon: 'dashboard',
        status: 'available',
        section: 'dashboard',
      },
    ],
  },
  {
    id: 'job-research',
    label: '岗位研究',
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
        icon: 'insights',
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
    id: 'candidate',
    label: '候选人',
    items: [
      {
        id: 'resumes',
        label: '简历解析',
        description: '上传简历并查看结构化技能证据',
        icon: 'resume',
        status: 'available',
        section: 'resumes',
        // GET /resumes/{id} is guarded by data.manage, not data.read.
        permission: 'data.manage',
      },
      {
        id: 'resume-skill-reviews',
        label: '简历技能复核',
        description: '裁决简历解析提出的候选技能并写入技能库',
        icon: 'quality',
        status: 'available',
        section: 'resume-skill-reviews',
      },
      {
        id: 'matching',
        label: '人岗匹配',
        description: '诊断岗位适配度、能力差距与学习路径',
        icon: 'matching',
        status: 'available',
        section: 'matching',
        permission: 'analysis.run',
      },
    ],
  },
  {
    id: 'standards',
    label: '标准',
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
        id: 'reviews',
        label: '审核队列',
        description: '查看真实审核状态与服务端允许动作',
        icon: 'review',
        status: 'available',
        section: 'reviews',
      },
    ],
  },
  {
    id: 'records',
    label: '记录与设置',
    items: [
      {
        id: 'audit',
        label: '审计记录',
        description: '按资源追踪变更前后数据与请求编号',
        icon: 'history',
        status: 'available',
        section: 'audit',
        permission: 'audit.read',
      },
      {
        id: 'workspace-admin',
        label: '工作区设置',
        description: '管理成员角色、邀请、API 密钥与工作区归属',
        icon: 'settings',
        status: 'available',
        section: 'workspace-admin',
        // Reading the workspace needs only workspace.read, but the page exists
        // to manage it; member.manage is the narrowest permission that makes
        // any panel on it actionable.
        permission: 'member.manage',
      },
    ],
  },
]

/*
 * 顶层二分。文档把能力分成「客户完成一次岗位研究的顺序」和「横向治理能力」两
 * 类，这里就照这条线切：左边是每天在做的事，右边是维护标准和留痕的地方。
 *
 * 分模式不是为了少显示几行，而是因为这两类的使用频率和使用者常常不同——研究
 * 的人一天进十次数据源和岗位库，几乎不碰领域字典；治理的人正好相反。
 */
export type NavigationModeId = 'research' | 'governance'

export type NavigationMode = {
  id: NavigationModeId
  label: string
  /** 属于该模式的分组 id，按显示顺序排列。 */
  groupIds: string[]
}

/*
 * 无标题的置顶组（任务工作台）不属于任何模式：它是两类工作共同的入口，切到
 * 哪一侧都应该在原地，所以渲染在模式切换器之上。
 */
export const navigationModes: NavigationMode[] = [
  { id: 'research', label: '研究', groupIds: ['job-research', 'candidate'] },
  { id: 'governance', label: '治理', groupIds: ['standards', 'records'] },
]

const modeByGroupId = new Map<string, NavigationModeId>(
  navigationModes.flatMap((mode) =>
    mode.groupIds.map((groupId) => [groupId, mode.id] as const),
  ),
)

const groupIdBySection = new Map<WorkspaceSection, string>(
  navigationGroups.flatMap((group) =>
    group.items.flatMap((item) =>
      item.section ? [[item.section, group.id] as const] : [],
    ),
  ),
)

/**
 * 深链、面包屑和最近访问都可能跳到当前模式之外的区域。那种情况下必须把导航
 * 切到目标所在的模式，否则当前项会藏在另一个标签页里，看起来像没选中。
 */
export function getModeForSection(section: WorkspaceSection): NavigationModeId {
  const groupId = groupIdBySection.get(section)
  const mode = groupId === undefined ? undefined : modeByGroupId.get(groupId)
  return mode ?? 'research'
}

export function getNavigationGroupsForMode(
  groups: NavigationGroup[],
  mode: NavigationModeId,
): NavigationGroup[] {
  return groups.filter((group) => modeByGroupId.get(group.id) === mode)
}

/** 不属于任何模式的组，渲染在模式切换器之上。 */
export function getModelessNavigationGroups(
  groups: NavigationGroup[],
): NavigationGroup[] {
  return groups.filter((group) => !modeByGroupId.has(group.id))
}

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
): boolean {
  const permission = navigationItemBySection[section]?.permission
  return permission ? roleHasPermission(role, permission) : true
}

export function isNavigationItemVisible(
  item: NavigationItem,
  role: WorkspaceRole | null | undefined,
): boolean {
  return item.permission ? roleHasPermission(role, item.permission) : true
}

/**
 * Drops sections the current role cannot read, then drops groups left empty.
 * A section the server would answer 403 for is removed rather than disabled:
 * a disabled row still suggests the capability exists behind some toggle.
 */
export function getNavigationGroupsForRole(
  role: WorkspaceRole | null | undefined,
  groups: NavigationGroup[] = navigationGroups,
): NavigationGroup[] {
  return groups.flatMap((group) => {
    const items = group.items.filter((item) =>
      isNavigationItemVisible(item, role),
    )
    return items.length > 0 ? [{ ...group, items }] : []
  })
}
