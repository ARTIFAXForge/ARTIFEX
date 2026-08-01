import type { DashboardIconName } from './DashboardIcon'

export type DashboardDestination =
  | 'data-sources'
  | 'fields'
  | 'imports'
  | 'reviews'

export type DashboardGuideStep = {
  label: string
  eyebrow: string
  title: string
  description: string
  actionLabel: string
  destination: DashboardDestination
  icon: DashboardIconName
}

export const dashboardGuideSteps: DashboardGuideStep[] = [
  {
    label: '接入数据源',
    eyebrow: 'DATA FOUNDATION',
    title: '连接可信的岗位数据源',
    description:
      '配置来源、信任等级与使用范围，为岗位数据治理建立可追溯的起点。',
    actionLabel: '管理数据源',
    destination: 'data-sources',
    icon: 'jobs',
  },
  {
    label: '导入岗位 JD',
    eyebrow: 'IMPORT PIPELINE',
    title: '创建岗位 JD 导入任务',
    description:
      '统一接收多源岗位描述，持续跟踪任务状态、处理进度与异常条目。',
    actionLabel: '创建导入任务',
    destination: 'imports',
    icon: 'imports',
  },
  {
    label: '沉淀技能证据',
    eyebrow: 'SKILL EVIDENCE',
    title: '把岗位语言转化为技能证据',
    description:
      '通过领域归一和证据追踪，让每一项技能都能回到真实岗位语境。',
    actionLabel: '查看领域字典',
    destination: 'fields',
    icon: 'skills',
  },
  {
    label: '审核与发布',
    eyebrow: 'QUALITY REVIEW',
    title: '完成人工复核与质量闭环',
    description:
      '集中处理待确认内容与异常结果，让发布后的岗位和技能数据更可信。',
    actionLabel: '进入审核中心',
    destination: 'reviews',
    icon: 'quality',
  },
]
