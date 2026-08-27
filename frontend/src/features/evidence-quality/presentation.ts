import { ApiRequestError } from '../../api/client.ts'
import type {
  CitationStatus,
  ClaimType,
  DuplicateClassification,
  EvidenceAssessmentStatus,
  EvidenceFreshness,
  EvidenceQualityFinding,
  EvidenceQualityReport,
  EvidenceRequirementType,
  EvidenceSourceType,
  EvidenceTrustLevel,
  JobQualityReasonDimensionKey,
} from './types'
import type { JobQualityMissingDimension, JobQualityScores } from '../jobs/api.ts'

export type EvidenceDimensionKey =
  | 'cross_source'
  | 'noise'
  | 'freshness'
  | 'duplication'
  | 'grounding'

export type EvidenceDimensionPresentation = {
  key: EvidenceDimensionKey
  label: string
  status: EvidenceAssessmentStatus
  keyValue: string
  summary: string
  metrics: Array<{ label: string; value: string }>
}

export const evidenceStatusLabels: Record<EvidenceAssessmentStatus, string> = {
  reliable: '证据结构较可靠',
  review_required: '需要人工复核',
  insufficient_evidence: '证据不足',
  not_assessed: '尚未评估',
}

export const evidenceStatusTones: Record<
  EvidenceAssessmentStatus,
  'success' | 'warning' | 'danger' | 'neutral'
> = {
  reliable: 'success',
  review_required: 'warning',
  insufficient_evidence: 'danger',
  not_assessed: 'neutral',
}

export const claimTypeLabels: Record<ClaimType, string> = {
  title: '岗位标题',
  field: '领域',
  level: '岗位层级',
  definition: '岗位定义',
  responsibility: '岗位职责',
  skill: '技能事实',
  scenario: '应用场景',
}

export const citationStatusLabels: Record<CitationStatus, string> = {
  complete: '引用完整',
  partial: '引用部分有效',
  missing: '引用缺失',
}

export const freshnessLabels: Record<EvidenceFreshness, string> = {
  fresh: '新鲜',
  aging: '接近陈旧阈值',
  stale: '陈旧',
  future: '发布时间在未来',
  unknown: '发布时间未知',
}

export const duplicateClassificationLabels: Record<DuplicateClassification, string> = {
  unique: '未识别重复',
  same_origin: '同源文档',
  exact_duplicate: '完全相同',
  near_duplicate: '近重复或疑似转载',
}

const evidenceSourceTypeLabels: Record<EvidenceSourceType, string> = {
  job_board: '招聘平台',
  company_site: '企业官网',
  public_dataset: '公开数据集',
  industry_report: '行业报告',
  technical_community: '技术社区',
  manual: '人工录入',
  resume_sample: '简历样本',
}

export function formatEvidenceSourceType(value: EvidenceSourceType): string {
  return evidenceSourceTypeLabels[value]
}

const evidenceFieldLabels: Record<string, string> = {
  artificial_intelligence: '人工智能',
  data_engineering: '数据工程',
  software_engineering: '软件工程',
  quality_management: '质量管理',
  finance_accounting: '财务会计',
  human_resources: '人力资源',
  marketing: '市场营销',
  sales: '销售',
  product_management: '产品管理',
  design: '设计',
  operations: '运营',
}

const evidenceLevelLabels: Record<string, string> = {
  intern: '实习',
  junior: '初级',
  intermediate: '中级',
  senior: '高级',
  expert: '专家',
}

export function formatEvidenceField(value: string): string {
  return evidenceFieldLabels[value] || value
}

export function formatEvidenceLevel(value: string): string {
  return evidenceLevelLabels[value] || value
}

export const findingSeverityLabels = {
  info: '提示',
  warning: '需关注',
  critical: '优先处理',
} as const

export type JdQualityDimensionKey =
  | 'data_record_score'
  | 'content_quality_score'
  | 'extraction_evidence_score'
  | 'temporal_score'
  | 'content_independence_score'

export type JdQualityDimensionPresentation = {
  key: JdQualityDimensionKey
  reasonKey: JobQualityReasonDimensionKey
  label: string
  weight: string
  description: string
  value: number | null
}

export const jdQualityStatusLabels: Record<
  JobQualityScores['score_status'],
  string
> = {
  scored: '已完成评分',
  partial: '部分评分',
  not_assessed: '尚未评估',
  expired: '评分已过期',
}

export const jdQualityStatusTones: Record<
  JobQualityScores['score_status'],
  'success' | 'warning' | 'danger' | 'neutral'
> = {
  scored: 'success',
  partial: 'warning',
  not_assessed: 'neutral',
  expired: 'danger',
}

export const jdQualityMissingDimensionLabels: Record<
  JobQualityMissingDimension,
  string
> = {
  data_record: '数据记录',
  content_quality: '内容质量',
  extraction_evidence: '抽取与证据',
  temporal: '时效性',
  content_independence: '内容独立性',
}

const jdQualityDimensions: Array<{
  key: JdQualityDimensionKey
  reasonKey: JobQualityReasonDimensionKey
  label: string
  weight: string
  description: string
}> = [
  {
    key: 'data_record_score',
    reasonKey: 'data_record',
    label: '数据记录',
    weight: '20%',
    description: '来源元数据、时间版本、可复现性与谱系完整度。',
  },
  {
    key: 'content_quality_score',
    reasonKey: 'content_quality',
    label: '内容质量',
    weight: '30%',
    description: 'JD 内容完整性、具体性、一致性与可抽取性。',
  },
  {
    key: 'extraction_evidence_score',
    reasonKey: 'extraction_evidence',
    label: '抽取与证据',
    weight: '20%',
    description: '结构化抽取结果、证据引用与业务约束的一致性。',
  },
  {
    key: 'temporal_score',
    reasonKey: 'temporal',
    label: '时效性',
    weight: '15%',
    description: '采集时滞、发布时间衰减与岗位状态观察。',
  },
  {
    key: 'content_independence_score',
    reasonKey: 'content_independence',
    label: '内容独立性',
    weight: '15%',
    description: '跨语料比较后的来源独立性与内容派生风险。',
  },
]

export function formatJdScore(value: number | null | undefined): string {
  if (value === null || value === undefined) return '未评分'
  return `${new Intl.NumberFormat('zh-CN', {
    maximumFractionDigits: 1,
  }).format(value)} 分`
}

export function presentJdQualityDimensions(
  scores: JobQualityScores | null | undefined,
): JdQualityDimensionPresentation[] {
  return jdQualityDimensions.map((dimension) => ({
    ...dimension,
    value: scores?.[dimension.key] ?? null,
  }))
}

export function formatRequirementType(value: EvidenceRequirementType | null): string {
  if (value === 'required') return '必需技能'
  if (value === 'preferred') return '优选技能'
  return '不适用'
}

export function formatTrustLevel(value: EvidenceTrustLevel): string {
  if (value === 'high') return '配置等级：高'
  if (value === 'medium') return '配置等级：中'
  if (value === 'low') return '配置等级：低'
  return `配置等级：${value}`
}

export function formatCleaningWarningCounts(
  warningCounts: Record<string, number>,
  nonPenalizedWarnings: string[],
): string {
  const nonPenalized = new Set(nonPenalizedWarnings)
  const entries = Object.entries(warningCounts)
  if (entries.length === 0) return '未返回 cleaning warning'
  return entries
    .sort(([left], [right]) => left.localeCompare(right))
    .map(([code, count]) => (
      `${code} × ${count}${nonPenalized.has(code) ? '（不计分）' : '（计分）'}`
    ))
    .join('；')
}

export function getSafeSourceUrl(value: string | null): string | null {
  if (!value) return null
  try {
    const url = new URL(value)
    return url.protocol === 'http:' || url.protocol === 'https:'
      ? url.toString()
      : null
  } catch {
    return null
  }
}

export function formatEvidenceScore(value: number | null): string {
  return value === null ? '未评分' : `${Math.round(value * 100)} 分`
}

export function formatEvidenceRatio(value: number | null): string {
  return value === null ? '未评估' : `${Math.round(value * 100)}%`
}

export function formatEvidenceDateTime(value: string | null): string {
  if (!value) return '未提供'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat('zh-CN', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date)
}

export function getReportAssessmentCoverage(report: EvidenceQualityReport): string {
  return `${report.scope.evaluated_document_count}/${report.scope.document_count} 份文档，${report.scope.independent_source_count} 个独立来源组`
}

export function presentEvidenceDimensions(
  report: EvidenceQualityReport,
): EvidenceDimensionPresentation[] {
  const { cross_source, noise, freshness, duplication, grounding } = report.dimensions
  if (report.report_mode === 'job_detail_fallback') {
    const referencedClaimCount = report.claim_support.filter(
      (claim) => claim.referenced_evidence_count > 0,
    ).length
    return [
      {
        key: 'cross_source',
        label: '交叉佐证',
        status: 'not_assessed',
        keyValue: '未评估',
        summary: '岗位详情没有返回来源台账，无法判断技能是否得到独立来源交叉佐证。',
        metrics: [{ label: '目标技能', value: String(cross_source.target_skill_count) }],
      },
      {
        key: 'noise',
        label: '清洗噪声',
        status: 'not_assessed',
        keyValue: '未评估',
        summary: report.policy.noise_interpretation,
        metrics: [{ label: '可见清洗结果', value: '0' }],
      },
      {
        key: 'freshness',
        label: '时效',
        status: 'not_assessed',
        keyValue: '未评估',
        summary: '岗位详情没有返回来源发布时间，无法执行时效衰减判断。',
        metrics: [{ label: '可见发布时间', value: '0' }],
      },
      {
        key: 'duplication',
        label: '重复与疑似转载',
        status: 'not_assessed',
        keyValue: '未评估',
        summary: duplication.statement,
        metrics: [{ label: '可比较原文', value: '0' }],
      },
      {
        key: 'grounding',
        label: '引用与幻觉控制',
        status: 'not_assessed',
        keyValue: `${referencedClaimCount} 项待核验`,
        summary: grounding.statement,
        metrics: [
          { label: '声明总数', value: String(grounding.total_claim_count) },
          { label: '已验证片段', value: '0' },
        ],
      },
    ]
  }
  const knownFreshnessCount = freshness.fresh_document_count
    + freshness.aging_document_count
    + freshness.stale_document_count
    + freshness.future_document_count
  const duplicatedCount = duplication.exact_duplicate_document_count
    + duplication.near_duplicate_document_count
    + duplication.same_origin_document_count
  const warningDetails = formatCleaningWarningCounts(
    noise.warning_counts,
    report.policy.non_penalized_cleaning_warnings,
  )

  const crossSourceStatus: EvidenceAssessmentStatus = cross_source.target_skill_count === 0
    ? 'not_assessed'
    : cross_source.unsupported_skill_count > 0
      ? 'insufficient_evidence'
      : cross_source.single_source_skill_count > 0
          || cross_source.requirement_conflict_count > 0
          || cross_source.trusted_independent_source_count
            < report.policy.reliable_min_independent_sources
        ? 'review_required'
        : 'reliable'
  const noiseStatus: EvidenceAssessmentStatus = report.scope.evaluated_document_count === 0
    ? 'not_assessed'
    : noise.noisy_document_count > 0 || noise.missing_result_document_count > 0
      ? 'review_required'
      : 'reliable'
  const freshnessStatus: EvidenceAssessmentStatus = report.scope.evaluated_document_count === 0
    ? 'not_assessed'
    : knownFreshnessCount === 0
      ? 'not_assessed'
      : freshness.stale_document_count > 0
          || freshness.future_document_count > 0
          || freshness.unknown_document_count > 0
        ? 'review_required'
        : 'reliable'
  const duplicationStatus: EvidenceAssessmentStatus = report.scope.evaluated_document_count === 0
    ? 'not_assessed'
    : duplicatedCount > 0
        || report.policy.comparison_truncated
        || report.policy.comparison_text_truncated_document_count > 0
      ? 'review_required'
      : 'reliable'
  const groundingStatus: EvidenceAssessmentStatus = {
    complete: 'reliable',
    partial: 'review_required',
    missing: 'insufficient_evidence',
    not_available: 'not_assessed',
  }[grounding.assessment] as EvidenceAssessmentStatus

  return [
    {
      key: 'cross_source',
      label: '交叉佐证',
      status: crossSourceStatus,
      keyValue: `${cross_source.corroborated_skill_count}/${cross_source.target_skill_count} 个技能`,
      summary: `技能计数只纳入策略认可等级的独立来源组；本次共有 ${cross_source.trusted_independent_source_count} 个认可来源组${cross_source.low_trust_only ? '，且当前仅有低等级来源' : ''}。其他来源保留供审阅，缺失不会自动当作反对证据。`,
      metrics: [
        { label: '单一来源', value: String(cross_source.single_source_skill_count) },
        { label: '无支持', value: String(cross_source.unsupported_skill_count) },
        { label: '要求冲突', value: String(cross_source.requirement_conflict_count) },
      ],
    },
    {
      key: 'noise',
      label: '清洗噪声',
      status: noiseStatus,
      keyValue: formatEvidenceScore(noise.score),
      summary: `共 ${noise.segment_count} 个片段，清洗策略移除 ${noise.removed_duplicate_count} 个重复片段。${warningDetails}。`,
      metrics: [
        { label: '噪声 / 缺清洗', value: `${noise.noisy_document_count} / ${noise.missing_result_document_count}` },
        { label: '计分 warning', value: `${noise.penalized_warning_count}/${noise.warning_count}` },
        { label: 'warning 类型', value: String(Object.keys(noise.warning_counts).length) },
      ],
    },
    {
      key: 'freshness',
      label: '时效',
      status: freshnessStatus,
      keyValue: `${freshness.fresh_document_count} 份新鲜`,
      summary: '时效只依据来源发布时间判定，不使用采集时间冒充发布时间。',
      metrics: [
        { label: '接近阈值', value: String(freshness.aging_document_count) },
        { label: '陈旧', value: String(freshness.stale_document_count) },
        { label: '未来 / 未知', value: `${freshness.future_document_count} / ${freshness.unknown_document_count}` },
      ],
    },
    {
      key: 'duplication',
      label: '近重复与疑似转载',
      status: duplicationStatus,
      keyValue: `${duplication.collapsed_document_count} 份折叠`,
      summary: duplication.statement,
      metrics: [
        { label: '完全相同', value: String(duplication.exact_duplicate_document_count) },
        { label: '近重复', value: String(duplication.near_duplicate_document_count) },
        { label: '同源', value: String(duplication.same_origin_document_count) },
      ],
    },
    {
      key: 'grounding',
      label: '引用完整性',
      status: groundingStatus,
      keyValue: formatEvidenceRatio(grounding.citation_coverage),
      summary: grounding.statement,
      metrics: [
        { label: '完整事实', value: String(grounding.complete_claim_count) },
        { label: '部分有效', value: String(grounding.partial_claim_count) },
        { label: '缺失引用', value: String(grounding.missing_claim_count) },
      ],
    },
  ]
}

const findingDimensionLabels: Record<string, string> = {
  NO_SOURCE_DOCUMENTS: '来源台账',
  SINGLE_INDEPENDENT_SOURCE: '交叉佐证',
  COMPARISON_TRUNCATED: '评估范围',
  COMPARISON_TEXT_TRUNCATED: '近重复比较范围',
  TARGET_SKILLS_NOT_AVAILABLE: '交叉佐证',
  LOW_TRUST_ONLY: '来源配置等级',
  TRUSTED_SOURCE_SHORTFALL: '来源配置等级',
  PUBLISHED_AT_UNKNOWN: '时效',
  STALE_SOURCE_DOCUMENTS: '时效',
  FUTURE_PUBLISHED_AT: '时效',
  CLEANING_NOISE_PRESENT: '清洗噪声',
  MISSING_CLEANING_RESULT: '清洗噪声',
  EXTRACTION_NOT_AVAILABLE: '引用完整性',
  CITATION_INCOMPLETE: '引用完整性',
  SKILL_REQUIREMENT_CONFLICT: '交叉佐证',
  NEAR_DUPLICATE_DOCUMENTS: '近重复与疑似转载',
  SEMANTIC_VERIFICATION_NOT_ASSESSED: '语义核验边界',
}

const findingGuidance: Record<string, string> = {
  NO_SOURCE_DOCUMENTS: '关联真实来源文档后重新读取该成果。',
  SINGLE_INDEPENDENT_SOURCE: '补充不同独立来源，并由人工核对其是否真实独立。',
  COMPARISON_TRUNCATED: '缩小岗位范围后重新评估。',
  COMPARISON_TEXT_TRUNCATED: '核对被截断文档，必要时离线使用完整文本复核近重复结果。',
  TARGET_SKILLS_NOT_AVAILABLE: '先建立带真实证据关系的目标技能，再重新执行交叉佐证。',
  LOW_TRUST_ONLY: '补充配置等级为中或高的独立来源，并人工核对来源真实性。',
  TRUSTED_SOURCE_SHORTFALL: '补充达到当前策略认可等级的独立来源，不能只增加同源转载。',
  PUBLISHED_AT_UNKNOWN: '补充真实发布时间，不使用采集时间代替。',
  STALE_SOURCE_DOCUMENTS: '补充近期来源并保留陈旧来源作为历史对照。',
  FUTURE_PUBLISHED_AT: '复核未来发布时间的时区、录入与来源真实性。',
  CLEANING_NOISE_PRESENT: '复核清洗警告与被移除的重复片段。',
  MISSING_CLEANING_RESULT: '先完成清洗，再评估噪声质量。',
  EXTRACTION_NOT_AVAILABLE: '先完成可追溯抽取，再检查引用完整性。',
  CITATION_INCOMPLETE: '逐条补齐或移除无法回到有效片段的原子事实。',
  SKILL_REQUIREMENT_CONFLICT: '人工确认技能应为必需还是优选，并保留决策记录。',
  NEAR_DUPLICATE_DOCUMENTS: '核对独立来源组，不把近重复直接认定为抄袭。',
  SEMANTIC_VERIFICATION_NOT_ASSESSED: '人工复核原子事实与引用片段的语义支持关系。',
}

export function getFindingDimensionLabel(finding: EvidenceQualityFinding): string {
  return findingDimensionLabels[finding.code] ?? '证据质量'
}

export function getFindingGuidance(finding: EvidenceQualityFinding): string {
  return findingGuidance[finding.code] ?? '根据详情定位来源或原子事实，并转人工复核。'
}

export type EvidenceQualityErrorPresentation = {
  title: string
  message: string
  retryable: boolean
}

export function presentEvidenceQualityError(
  error: unknown,
): EvidenceQualityErrorPresentation {
  if (error instanceof ApiRequestError) {
    if (error.status === 404) {
      return {
        title: '未找到 JD 评分',
        message: '该岗位不存在，或当前工作区无法读取该岗位。',
        retryable: false,
      }
    }
    if (error.status === 403) {
      return {
        title: '无权查看 JD 评分',
        message: '当前工作区角色没有查看该岗位评分与证据对照的权限。',
        retryable: false,
      }
    }
    if (error.status === 0 || error.code === 'NETWORK_ERROR') {
      return {
        title: 'JD 评分服务暂不可用',
        message: '无法连接服务，请检查网络后重新加载。',
        retryable: true,
      }
    }
    return {
      title: 'JD 评分读取失败',
      message: error.message,
      retryable: true,
    }
  }

  return {
    title: 'JD 评分读取失败',
    message: error instanceof Error ? error.message : '服务返回了未知错误。',
    retryable: true,
  }
}
