import type { GraphNodeKind } from './graphModel'

const nodeKinds: Record<GraphNodeKind, string> = {
  Job: 'Job',
  Field: 'Field',
  Skill: 'Skill',
  Evidence: 'Evidence',
  Source: 'Source',
  Unknown: 'Unknown',
}

const relations: Record<string, string> = {
  BELONGS_TO_FIELD: 'Belongs to field',
  REQUIRES: 'Required skill',
  PREFERS: 'Preferred skill',
  SUPPORTED_BY: 'Supported by evidence',
  FROM_SOURCE: 'From source',
}

const skillCategories: Record<string, string> = {
  __unknown__: 'Uncategorized',
  __other_technologies__: 'Other technologies',
  software_development: 'Software development',
  data_ai: 'Data and AI',
  digital_tools: 'Digital tools',
  infrastructure_network: 'Infrastructure and networking',
  cybersecurity_privacy: 'Security and privacy',
  hardware_automation: 'Hardware and automation',
  science_engineering: 'Science and engineering',
  quantitative_methods: 'Quantitative methods',
  business_finance: 'Business and finance',
  sales_marketing: 'Sales and marketing',
  operations_supply_chain: 'Operations and supply chain',
  service_customer: 'Service and customer',
  law_policy_compliance: 'Legal and compliance',
  quality_safety: 'Quality and safety',
  domain_knowledge: 'Domain knowledge',
  design_creative: 'Design and creative',
  education_training: 'Education and training',
  language_communication: 'Language and communication',
  interpersonal: 'Collaboration',
  management_leadership: 'Management and leadership',
  physical_practical: 'Physical and practical',
}

const jobLevels: Record<string, string> = {
  __unknown__: 'Unclassified',
  intern: 'Intern',
  junior: 'Junior',
  intermediate: 'Intermediate',
  senior: 'Senior',
  expert: 'Expert',
}

const displayText: Record<string, string> = {
  '名称': 'Name',
  '显示名': 'Display name',
  '领域': 'Field',
  '层级': 'Level',
  '置信度': 'Confidence',
  '必备技能数': 'Required skills',
  '加分技能数': 'Preferred skills',
  '技术栈': 'Technology',
  '关联岗位数': 'Related jobs',
  '岗位数': 'Jobs',
  '证据数': 'Evidence',
  '领域代码': 'Field code',
  '来源': 'Source',
  '岗位': 'Job',
  '技能': 'Skill',
  '证据': 'Evidence',
  '关系': 'Relation',
  '未提供': 'Not provided',
  '该字段不在图谱投影中': 'Not included in the graph projection',
  '未知节点': 'Unknown node',
  '未分类': 'Uncategorized',
  '未分级': 'Unclassified',
  '其他关系': 'Other relation',
}

export function graphNodeKindLabel(kind: GraphNodeKind, english: boolean): string {
  return english ? nodeKinds[kind] : ({
    Job: '岗位', Field: '领域', Skill: '技能', Evidence: '证据', Source: '来源', Unknown: '未知',
  } as const)[kind]
}

export function graphRelationLabel(type: string, english: boolean): string {
  if (english) return relations[type] ?? 'Other relation'
  return ({
    BELONGS_TO_FIELD: '属于领域', REQUIRES: '必备技能', PREFERS: '加分技能', SUPPORTED_BY: '证据支撑', FROM_SOURCE: '来自来源',
  } as Record<string, string>)[type] ?? '其他关系'
}

export function graphSkillCategoryLabel(code: string, current: string, english: boolean): string {
  return english ? skillCategories[code] ?? code : current
}

export function graphJobLevelLabel(code: string, current: string, english: boolean): string {
  return english ? jobLevels[code] ?? code : current
}

export function translateGraphDisplayText(value: string, english: boolean): string {
  return english ? displayText[value] ?? value : value
}
