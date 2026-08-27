import type {
  SkillCategory,
  SkillLibraryStatus,
  SkillReviewStatus,
} from './types'

export const skillCategoryOrder: SkillCategory[] = [
  'software_development',
  'data_ai',
  'digital_tools',
  'infrastructure_network',
  'cybersecurity_privacy',
  'hardware_automation',
  'science_engineering',
  'quantitative_methods',
  'business_finance',
  'sales_marketing',
  'operations_supply_chain',
  'service_customer',
  'law_policy_compliance',
  'quality_safety',
  'domain_knowledge',
  'design_creative',
  'education_training',
  'language_communication',
  'interpersonal',
  'management_leadership',
  'physical_practical',
]

const knownSkillStatuses: SkillReviewStatus[] = [
  'draft',
  'needs_review',
  'approved',
  'rejected',
  'published',
  'archived',
]

export const skillStatusOrder: SkillLibraryStatus[] = [
  'archived',
  'published',
]

const categoryLabels: Record<SkillCategory, string> = {
  software_development: '软件研发',
  data_ai: '数据与人工智能',
  digital_tools: '数字化工具',
  infrastructure_network: '基础设施与网络',
  cybersecurity_privacy: '网络安全与隐私',
  hardware_automation: '硬件与自动化',
  science_engineering: '科学与工程',
  quantitative_methods: '定量方法',
  business_finance: '商业与财务',
  sales_marketing: '销售与市场',
  operations_supply_chain: '运营与供应链',
  service_customer: '服务与客户',
  law_policy_compliance: '法律政策与合规',
  quality_safety: '质量与安全',
  domain_knowledge: '行业领域知识',
  design_creative: '设计与创意',
  education_training: '教育与培训',
  language_communication: '语言与沟通',
  interpersonal: '人际协作',
  management_leadership: '管理与领导',
  physical_practical: '体能与实操',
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
  return categoryLabels[category as SkillCategory] ?? '未知分类'
}

export function getSkillStatusLabel(status: string): string {
  return statusLabels[status as SkillReviewStatus] ?? '未知状态'
}

export function getSkillStatusClassName(status: string): string {
  return knownSkillStatuses.includes(status as SkillReviewStatus)
    ? status
    : 'unknown'
}

export function sortSkillsByLifecycle<T extends { status: string }>(
  items: readonly T[],
): T[] {
  return [...items].sort(
    (left, right) =>
      Number(left.status === 'archived') -
      Number(right.status === 'archived'),
  )
}
