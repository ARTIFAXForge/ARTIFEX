import type { SkillCategory, SkillReviewStatus } from './types'

export const skillCategoryOrder: SkillCategory[] = [
  'programming_language',
  'framework',
  'database',
  'cloud_native',
  'ai_foundation',
  'ai_application',
  'data_engineering',
  'iot',
  'engineering_practice',
  'soft_skill',
]

export const skillStatusOrder: SkillReviewStatus[] = [
  'draft',
  'needs_review',
  'approved',
  'rejected',
  'published',
  'archived',
]

const categoryLabels: Record<SkillCategory, string> = {
  programming_language: '编程语言',
  framework: '框架',
  database: '数据库',
  cloud_native: '云原生',
  ai_foundation: 'AI 基础',
  ai_application: 'AI 应用',
  data_engineering: '数据工程',
  iot: '物联网',
  engineering_practice: '工程实践',
  soft_skill: '通用能力',
}

const statusLabels: Record<SkillReviewStatus, string> = {
  draft: '草稿',
  needs_review: '待审核',
  approved: '已通过',
  rejected: '已驳回',
  published: '已发布',
  archived: '已归档',
}

export function getSkillCategoryLabel(category: string): string {
  return (
    categoryLabels[category as SkillCategory] ??
    `未知分类（${category || '空值'}）`
  )
}

export function getSkillStatusLabel(status: string): string {
  return (
    statusLabels[status as SkillReviewStatus] ??
    `未知状态（${status || '空值'}）`
  )
}

export function getSkillStatusClassName(status: string): string {
  return skillStatusOrder.includes(status as SkillReviewStatus)
    ? status
    : 'unknown'
}
