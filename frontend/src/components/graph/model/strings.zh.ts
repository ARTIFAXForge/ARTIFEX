/**
 * 图谱内核的**全部**中文字面量。
 *
 * 内核逻辑不再内联任何可见文案：节点/关系名、技能类目、岗位级别、兜底文案与
 * 详情字段名都从这里取。字面量以 `as const` 声明，键集合派生出编译期类型
 * （SkillCategoryCode / JobLevelCode / GraphDetailLabelKey），因此新增一个
 * 后端枚举值却忘了配文案会在类型层暴露，而不是悄悄退化成原始英文枚举。
 *
 * 对外的取值一律走 `getXxxLabel(code, strings = graphStrings)`：默认参数即
 * 注入点，替换语言包不需要改任何调用点。
 */

import type { GraphNodeKind } from './graphTypes.ts'

/** 五类节点 + 未知降级的可见名。 */
const nodeKindLabelSource = {
  Job: '岗位',
  Field: '领域',
  Skill: '技能',
  Evidence: '证据',
  Source: '来源',
  Unknown: '未知',
} as const

/** 取不到业务展示名时的兜底标题，按节点类型分别给出。 */
const nodeFallbackLabelSource = {
  Job: '未命名岗位',
  Field: '未命名领域',
  Skill: '未命名技能',
  Evidence: '未命名证据',
  Source: '未命名来源',
  Unknown: '未标注节点',
} as const

/** 与 replace_job_projection.cypher 写入的关系类型一致。 */
const relationLabelSource = {
  BELONGS_TO_FIELD: '属于领域',
  REQUIRES: '必备技能',
  PREFERS: '加分技能',
  SUPPORTED_BY: '证据支撑',
  FROM_SOURCE: '来自来源',
} as const

/** 技术栈的可见中文标签。 */
const skillCategoryLabelSource = {
  software_development: '软件开发',
  data_ai: '数据与人工智能',
  digital_tools: '数字化工具',
  infrastructure_network: '基础设施与网络',
  cybersecurity_privacy: '安全与隐私',
  hardware_automation: '硬件与自动化',
  science_engineering: '科学与工程',
  quantitative_methods: '量化方法',
  business_finance: '业务与财务',
  sales_marketing: '销售与市场',
  operations_supply_chain: '运营与供应链',
  service_customer: '服务与客户',
  law_policy_compliance: '法务与合规',
  quality_safety: '质量与安全',
  domain_knowledge: '行业知识',
  design_creative: '设计与创意',
  education_training: '教育与培训',
  language_communication: '语言与沟通',
  interpersonal: '人际协作',
  management_leadership: '管理与领导',
  physical_practical: '体能与实务',
} as const

/** 级别标签与后端 JobLevel 枚举一一对应。 */
const jobLevelLabelSource = {
  intern: '实习',
  junior: '初级',
  intermediate: '中级',
  senior: '高级',
  expert: '专家',
} as const

/** 详情检查器的字段名。key 是稳定的展示键，中文只在这里出现一次。 */
const detailLabelSource = {
  name: '名称',
  displayName: '显示名',
  field: '领域',
  level: '层级',
  confidence: '置信度',
  requiredSkillCount: '必备技能数',
  preferredSkillCount: '加分技能数',
  category: '技术栈',
  jobCount: '关联岗位数',
  fieldJobCount: '岗位数',
  evidenceCount: '证据数',
  fieldCode: '领域代码',
  source: '来源',
} as const

/** 各类缺失/降级文案。 */
const fallbackTextSource = {
  /** 检查器里显式的缺失值，好过编造一个业务值。 */
  detailMissingValue: '未提供',
  /** 图谱投影没有复制岗位库编号时，必须把缺失层级说清楚。 */
  projectionMissingValue: '该字段不在图谱投影中',
  unknownRelation: '其他关系',
  unknownRelationType: '未知关系',
  unknownSkillCategory: '未知分类',
  unknownJobLevel: '未知层级',
  otherTechnologies: '其他技术栈',
  uncategorizedSkill: '未分类',
  unclassifiedJob: '未分级',
} as const

export type SkillCategoryCode = keyof typeof skillCategoryLabelSource
export type JobLevelCode = keyof typeof jobLevelLabelSource
export type GraphDetailLabelKey = keyof typeof detailLabelSource
export type GraphRelationType = keyof typeof relationLabelSource

/** 内核唯一的文案包。替换它即可整体换语言。 */
export const graphStrings = {
  nodeKindLabels: nodeKindLabelSource,
  nodeFallbackLabels: nodeFallbackLabelSource,
  relationLabels: relationLabelSource,
  skillCategoryLabels: skillCategoryLabelSource,
  jobLevelLabels: jobLevelLabelSource,
  detailLabels: detailLabelSource,
  fallbackText: fallbackTextSource,
} as const

export type GraphStrings = typeof graphStrings

/*
 * 开放式查表一律用 Record<string, string> 视图：类目与级别的取值来自后端枚举，
 * 调用点拿到的是运行期字符串，用字面量联合会把「未知值走兜底」这条真实路径
 * 变成编译错误。字面量来源仍是上面的 as const 对象，两者不会漂移。
 */
export const graphNodeKindLabels: Record<GraphNodeKind, string> = nodeKindLabelSource
export const graphRelationLabels: Record<string, string> = relationLabelSource
export const skillCategoryLabels: Record<string, string> = skillCategoryLabelSource
export const jobLevelLabels: Record<string, string> = jobLevelLabelSource

/** 技能类目顺序即文案表的键序，图例与坐标轴共用它。 */
export const skillCategoryOrder: readonly string[] = Object.keys(skillCategoryLabelSource)
export const jobLevelOrder: readonly string[] = Object.keys(jobLevelLabelSource)

export function getGraphNodeKindLabel(
  kind: GraphNodeKind,
  strings: GraphStrings = graphStrings,
): string {
  return strings.nodeKindLabels[kind]
}

export function getGraphNodeFallbackLabel(
  kind: GraphNodeKind,
  strings: GraphStrings = graphStrings,
): string {
  return strings.nodeFallbackLabels[kind]
}

export function getGraphRelationLabel(
  relationType: string,
  strings: GraphStrings = graphStrings,
): string {
  const labels: Record<string, string> = strings.relationLabels
  return labels[relationType] ?? strings.fallbackText.unknownRelation
}

/**
 * 查得到就返回文案，查不到返回 null。
 * 「未配文案」和「文案恰好等于 code」是两件事，调用点需要分得开。
 */
export function findSkillCategoryLabel(
  category: string,
  strings: GraphStrings = graphStrings,
): string | null {
  const labels: Record<string, string> = strings.skillCategoryLabels
  return labels[category] ?? null
}

export function findJobLevelLabel(
  level: string,
  strings: GraphStrings = graphStrings,
): string | null {
  const labels: Record<string, string> = strings.jobLevelLabels
  return labels[level] ?? null
}

/** 未知类目回落到原始 code，调用点因此永远拿得到一个可显示的值。 */
export function getSkillCategoryLabel(
  category: string,
  strings: GraphStrings = graphStrings,
): string {
  return findSkillCategoryLabel(category, strings) ?? category
}

export function getJobLevelLabel(
  level: string,
  strings: GraphStrings = graphStrings,
): string {
  return findJobLevelLabel(level, strings) ?? level
}

export function getGraphDetailLabel(
  key: GraphDetailLabelKey,
  strings: GraphStrings = graphStrings,
): string {
  return strings.detailLabels[key]
}

/** 检查器里显式的缺失值。 */
export const graphDetailMissingValue = fallbackTextSource.detailMissingValue
/** 图谱投影没有复制岗位库编号时的说明文案。 */
export const graphProjectionMissingValue = fallbackTextSource.projectionMissingValue
