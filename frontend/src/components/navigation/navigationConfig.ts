import type { NavigationIconName } from './NavigationIcon'

export type WorkspaceSection =
  | 'dashboard'
  | 'data-sources'
  | 'fields'
  | 'imports'
  | 'jobs'
  | 'reviews'

export type NavigationItem = {
  id: string
  label: string
  description: string
  icon: NavigationIconName
  status: 'available' | 'planned'
  section?: WorkspaceSection
}

export type NavigationGroup = {
  id: string
  label: string
  items: NavigationItem[]
}

export const workspaceSectionLabels: Record<WorkspaceSection, string> = {
  dashboard: 'Dashboard',
  'data-sources': '数据源',
  fields: '领域字典',
  imports: '任务中心',
  jobs: '岗位库',
  reviews: '审核中心',
}

export const workspaceSectionGroups: Record<WorkspaceSection, string> = {
  dashboard: '运营概览',
  'data-sources': '数据管理',
  fields: '数据管理',
  imports: '任务监控',
  jobs: '岗位洞察',
  reviews: '任务监控',
}

export const navigationGroups: NavigationGroup[] = [
  {
    id: 'overview',
    label: '运营概览',
    items: [
      {
        id: 'dashboard',
        label: 'Dashboard',
        description: '查看岗位、技能与导入质量概览',
        icon: 'dashboard',
        status: 'available',
        section: 'dashboard',
      },
    ],
  },
  {
    id: 'data-management',
    label: '数据管理',
    items: [
      {
        id: 'data-sources',
        label: '数据源',
        description: '维护岗位数据来源与信任等级',
        icon: 'database',
        status: 'available',
        section: 'data-sources',
      },
      {
        id: 'fields',
        label: '领域字典',
        description: '查看岗位领域代码与发布状态',
        icon: 'dictionary',
        status: 'available',
        section: 'fields',
      },
      {
        id: 'data-quality',
        label: '数据清洗与质量',
        description: '查看清洗、重复与质量证据',
        icon: 'quality',
        status: 'planned',
      },
    ],
  },
  {
    id: 'task-monitoring',
    label: '任务监控',
    items: [
      {
        id: 'imports',
        label: '任务中心',
        description: '跨数据源查看岗位 JD 导入任务',
        icon: 'imports',
        status: 'available',
        section: 'imports',
      },
      {
        id: 'reviews',
        label: '审核中心',
        description: '统一查看岗位、技能与领域审核队列',
        icon: 'review',
        status: 'available',
        section: 'reviews',
      },
    ],
  },
  {
    id: 'job-insights',
    label: '岗位洞察',
    items: [
      {
        id: 'jobs',
        label: '岗位库',
        description: '查看岗位定义、职责与技能证据',
        icon: 'insights',
        status: 'available',
        section: 'jobs',
      },
    ],
  },
  {
    id: 'capability-graph',
    label: '能力图谱',
    items: [
      {
        id: 'capability-graph',
        label: '能力图谱',
        description: '查看技能节点、关系与来源证据',
        icon: 'graph',
        status: 'planned',
      },
    ],
  },
  {
    id: 'talent-services',
    label: '人岗服务',
    items: [
      {
        id: 'resume-matching',
        label: '简历与匹配',
        description: '分析匹配结果、差距与学习路径',
        icon: 'matching',
        status: 'planned',
      },
    ],
  },
  {
    id: 'quality-evaluation',
    label: '质量评估',
    items: [
      {
        id: 'evaluation',
        label: '评测',
        description: '管理指标、测试集与失败样本',
        icon: 'evaluation',
        status: 'planned',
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
