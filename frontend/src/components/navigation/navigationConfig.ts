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
  label: string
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
  dashboard: '工作区',
  'data-sources': '数据与导入',
  imports: '数据与导入',
  resumes: '数据与导入',
  'resume-skill-reviews': '治理',
  matching: '分析与提升',
  jobs: '岗位知识',
  fields: '岗位知识',
  skills: '岗位知识',
  graphs: '岗位知识',
  reviews: '治理',
  audit: '治理',
  'workspace-admin': '治理',
}

export const navigationGroups: NavigationGroup[] = [
  {
    id: 'workspace',
    label: '工作区',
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
    id: 'data-and-imports',
    label: '数据与导入',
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
        id: 'resumes',
        label: '简历解析',
        description: '上传简历并查看结构化技能证据',
        icon: 'resume',
        status: 'available',
        section: 'resumes',
        // GET /resumes/{id} is guarded by data.manage, not data.read.
        permission: 'data.manage',
      },
    ],
  },
  {
    id: 'knowledge',
    label: '岗位知识',
    items: [
      {
        id: 'jobs',
        label: '岗位库',
        description: '查看、创建并更新岗位版本',
        icon: 'insights',
        status: 'available',
        section: 'jobs',
      },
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
    id: 'analysis',
    label: '分析与提升',
    items: [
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
    id: 'governance',
    label: '治理',
    items: [
      {
        id: 'reviews',
        label: '审核队列',
        description: '查看真实审核状态与服务端允许动作',
        icon: 'review',
        status: 'available',
        section: 'reviews',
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
): NavigationGroup[] {
  return navigationGroups.flatMap((group) => {
    const items = group.items.filter((item) =>
      isNavigationItemVisible(item, role),
    )
    return items.length > 0 ? [{ ...group, items }] : []
  })
}
