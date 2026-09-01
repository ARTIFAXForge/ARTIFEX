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

export const evidenceStatusLabelsEn: typeof evidenceStatusLabels = {
  reliable: 'Evidence is reliable', review_required: 'Manual review required', insufficient_evidence: 'Insufficient evidence', not_assessed: 'Not assessed',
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

export const claimTypeLabelsEn: typeof claimTypeLabels = {
  title: 'Job title', field: 'Field', level: 'Job level', definition: 'Job definition', responsibility: 'Responsibility', skill: 'Skill fact', scenario: 'Scenario',
}

export const citationStatusLabels: Record<CitationStatus, string> = {
  complete: '引用完整',
  partial: '引用部分有效',
  missing: '引用缺失',
}

export const citationStatusLabelsEn: typeof citationStatusLabels = {
  complete: 'Complete citations', partial: 'Partially valid citations', missing: 'Missing citations',
}

export const freshnessLabels: Record<EvidenceFreshness, string> = {
  fresh: '新鲜',
  aging: '接近陈旧阈值',
  stale: '陈旧',
  future: '发布时间在未来',
  unknown: '发布时间未知',
}

export const freshnessLabelsEn: typeof freshnessLabels = {
  fresh: 'Fresh', aging: 'Approaching staleness threshold', stale: 'Stale', future: 'Published in the future', unknown: 'Publish time unknown',
}

export const duplicateClassificationLabels: Record<DuplicateClassification, string> = {
  unique: '未识别重复',
  same_origin: '同源文档',
  exact_duplicate: '完全相同',
  near_duplicate: '近重复或疑似转载',
}

export const duplicateClassificationLabelsEn: typeof duplicateClassificationLabels = {
  unique: 'No duplicate detected', same_origin: 'Same-origin document', exact_duplicate: 'Exact duplicate', near_duplicate: 'Near duplicate or suspected repost',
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

const evidenceSourceTypeLabelsEn: typeof evidenceSourceTypeLabels = {
  job_board: 'Job board', company_site: 'Company website', public_dataset: 'Public dataset', industry_report: 'Industry report', technical_community: 'Technical community', manual: 'Manual entry', resume_sample: 'Resume sample',
}

export function formatEvidenceSourceType(value: EvidenceSourceType, english = false): string {
  return (english ? evidenceSourceTypeLabelsEn : evidenceSourceTypeLabels)[value]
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

const evidenceLevelLabelsEn: Record<string, string> = {
  intern: 'Intern', junior: 'Junior', intermediate: 'Intermediate', senior: 'Senior', expert: 'Expert',
}

export function formatEvidenceField(value: string, english = false): string {
  if (english) return value.split('_').map((part) => part.charAt(0).toUpperCase() + part.slice(1)).join(' ')
  return evidenceFieldLabels[value] || value
}

export function formatEvidenceLevel(value: string, english = false): string {
  return (english ? evidenceLevelLabelsEn : evidenceLevelLabels)[value] || value
}

export const findingSeverityLabels = {
  info: '提示',
  warning: '需关注',
  critical: '优先处理',
} as const

export const findingSeverityLabelsEn: Record<keyof typeof findingSeverityLabels, string> = {
  info: 'Information', warning: 'Needs attention', critical: 'Priority issue',
}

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

export const jdQualityStatusLabelsEn: typeof jdQualityStatusLabels = {
  scored: 'Scored', partial: 'Partially scored', not_assessed: 'Not assessed', expired: 'Score expired',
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


export const jdQualityMissingDimensionLabelsEn: typeof jdQualityMissingDimensionLabels = {
  data_record: 'Data record', content_quality: 'Content quality', extraction_evidence: 'Extraction and evidence', temporal: 'Freshness', content_independence: 'Content independence',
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

export function formatJdScore(value: number | null | undefined, english = false): string {
  if (value === null || value === undefined) return english ? 'Not scored' : '未评分'
  const formatted = new Intl.NumberFormat(english ? 'en-US' : 'zh-CN', {
    maximumFractionDigits: 1,
  }).format(value)
  return english ? `${formatted} points` : `${formatted} 分`
}

export function presentJdQualityDimensions(
  scores: JobQualityScores | null | undefined,
  english = false,
): JdQualityDimensionPresentation[] {
  const englishCopy: Record<JdQualityDimensionKey, { label: string; description: string }> = {
    data_record_score: { label: 'Data record', description: 'Source metadata, temporal versions, reproducibility, and lineage completeness.' },
    content_quality_score: { label: 'Content quality', description: 'JD completeness, specificity, consistency, and extractability.' },
    extraction_evidence_score: { label: 'Extraction and evidence', description: 'Consistency among structured extraction, citations, and business constraints.' },
    temporal_score: { label: 'Freshness', description: 'Collection lag, publish-time decay, and observed job status.' },
    content_independence_score: { label: 'Content independence', description: 'Source independence and content derivation risk across the corpus.' },
  }
  return jdQualityDimensions.map((dimension) => ({
    ...dimension,
    ...(english ? englishCopy[dimension.key] : {}),
    value: scores?.[dimension.key] ?? null,
  }))
}

export function formatRequirementType(value: EvidenceRequirementType | null, english = false): string {
  if (value === 'required') return english ? 'Required skill' : '必需技能'
  if (value === 'preferred') return english ? 'Preferred skill' : '优选技能'
  return english ? 'Not applicable' : '不适用'
}

export function formatTrustLevel(value: EvidenceTrustLevel, english = false): string {
  if (value === 'high') return english ? 'Configured level: High' : '配置等级：高'
  if (value === 'medium') return english ? 'Configured level: Medium' : '配置等级：中'
  if (value === 'low') return english ? 'Configured level: Low' : '配置等级：低'
  return english ? `Configured level: ${value}` : `配置等级：${value}`
}

export function formatCleaningWarningCounts(
  warningCounts: Record<string, number>,
  nonPenalizedWarnings: string[],
  english = false,
): string {
  const nonPenalized = new Set(nonPenalizedWarnings)
  const entries = Object.entries(warningCounts)
  if (entries.length === 0) return english ? 'No cleaning warnings returned' : '未返回 cleaning warning'
  return entries
    .sort(([left], [right]) => left.localeCompare(right))
    .map(([code, count]) => (
      `${code} × ${count}${nonPenalized.has(code) ? (english ? ' (not penalized)' : '（不计分）') : (english ? ' (penalized)' : '（计分）')}`
    ))
    .join(english ? '; ' : '；')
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

export function formatEvidenceScore(value: number | null, english = false): string {
  return value === null ? (english ? 'Not scored' : '未评分') : (english ? `${Math.round(value * 100)} points` : `${Math.round(value * 100)} 分`)
}

export function formatEvidenceRatio(value: number | null, english = false): string {
  return value === null ? (english ? 'Not assessed' : '未评估') : `${Math.round(value * 100)}%`
}

export function formatEvidenceDateTime(value: string | null, english = false): string {
  if (!value) return english ? 'Not provided' : '未提供'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat(english ? 'en-US' : 'zh-CN', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date)
}

export function getReportAssessmentCoverage(report: EvidenceQualityReport, english = false): string {
  return english
    ? `${report.scope.evaluated_document_count}/${report.scope.document_count} documents, ${report.scope.independent_source_count} independent source groups`
    : `${report.scope.evaluated_document_count}/${report.scope.document_count} 份文档，${report.scope.independent_source_count} 个独立来源组`
}

export function presentEvidenceDimensions(
  report: EvidenceQualityReport,
  english = false,
): EvidenceDimensionPresentation[] {
  const text = (chinese: string, englishText: string) => english ? englishText : chinese
  const { cross_source, noise, freshness, duplication, grounding } = report.dimensions
  if (report.report_mode === 'job_detail_fallback') {
    const referencedClaimCount = report.claim_support.filter(
      (claim) => claim.referenced_evidence_count > 0,
    ).length
    return [
      {
        key: 'cross_source',
        label: text('交叉佐证', 'Cross-source corroboration'),
        status: 'not_assessed',
        keyValue: text('未评估', 'Not assessed'),
        summary: text('岗位详情没有返回来源台账，无法判断技能是否得到独立来源交叉佐证。', 'The job detail returned no source ledger, so independent cross-source corroboration cannot be assessed.'),
        metrics: [{ label: text('目标技能', 'Target skills'), value: String(cross_source.target_skill_count) }],
      },
      {
        key: 'noise',
        label: text('清洗噪声', 'Cleaning noise'),
        status: 'not_assessed',
        keyValue: text('未评估', 'Not assessed'),
        summary: english ? 'No source ledger is available to assess cleaning noise.' : report.policy.noise_interpretation,
        metrics: [{ label: text('可见清洗结果', 'Visible cleaning results'), value: '0' }],
      },
      {
        key: 'freshness',
        label: text('时效', 'Freshness'),
        status: 'not_assessed',
        keyValue: text('未评估', 'Not assessed'),
        summary: text('岗位详情没有返回来源发布时间，无法执行时效衰减判断。', 'The job detail returned no source publication times, so freshness decay cannot be assessed.'),
        metrics: [{ label: text('可见发布时间', 'Visible publish times'), value: '0' }],
      },
      {
        key: 'duplication',
        label: text('重复与疑似转载', 'Duplicates and suspected reposts'),
        status: 'not_assessed',
        keyValue: text('未评估', 'Not assessed'),
        summary: english ? 'No comparable source text is available.' : duplication.statement,
        metrics: [{ label: text('可比较原文', 'Comparable source text'), value: '0' }],
      },
      {
        key: 'grounding',
        label: text('引用与幻觉控制', 'Citations and hallucination control'),
        status: 'not_assessed',
        keyValue: text(`${referencedClaimCount} 项待核验`, `${referencedClaimCount} items to verify`),
        summary: english ? 'Claims with references still require source verification.' : grounding.statement,
        metrics: [
          { label: text('声明总数', 'Total claims'), value: String(grounding.total_claim_count) },
          { label: text('已验证片段', 'Verified excerpts'), value: '0' },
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
    english,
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
      label: text('交叉佐证', 'Cross-source corroboration'),
      status: crossSourceStatus,
      keyValue: text(`${cross_source.corroborated_skill_count}/${cross_source.target_skill_count} 个技能`, `${cross_source.corroborated_skill_count}/${cross_source.target_skill_count} skills`),
      summary: text(`技能计数只纳入策略认可等级的独立来源组；本次共有 ${cross_source.trusted_independent_source_count} 个认可来源组${cross_source.low_trust_only ? '，且当前仅有低等级来源' : ''}。其他来源保留供审阅，缺失不会自动当作反对证据。`, `Skill counts include only independent source groups at policy-approved levels. This assessment has ${cross_source.trusted_independent_source_count} approved groups${cross_source.low_trust_only ? ', with only low-level sources currently available' : ''}. Other sources remain available for review; absence is not treated as counterevidence.`),
      metrics: [
        { label: text('单一来源', 'Single source'), value: String(cross_source.single_source_skill_count) },
        { label: text('无支持', 'Unsupported'), value: String(cross_source.unsupported_skill_count) },
        { label: text('要求冲突', 'Requirement conflicts'), value: String(cross_source.requirement_conflict_count) },
      ],
    },
    {
      key: 'noise',
      label: text('清洗噪声', 'Cleaning noise'),
      status: noiseStatus,
      keyValue: formatEvidenceScore(noise.score, english),
      summary: noiseStatus === 'not_assessed'
        ? text(report.policy.missing_cleaning_result_interpretation, 'No cleaning ledger is available, so noise has not been scored.')
        : text(`共 ${noise.segment_count} 个片段，清洗策略移除 ${noise.removed_duplicate_count} 个重复片段。${warningDetails}。`, `${noise.segment_count} excerpts were assessed; cleaning removed ${noise.removed_duplicate_count} duplicate excerpts. ${warningDetails}.`),
      metrics: [
        { label: text('噪声 / 缺清洗', 'Noisy / missing cleaning'), value: `${noise.noisy_document_count} / ${noise.missing_result_document_count}` },
        { label: text('计分 warning', 'Penalized warnings'), value: `${noise.penalized_warning_count}/${noise.warning_count}` },
        { label: text('warning 类型', 'Warning types'), value: String(Object.keys(noise.warning_counts).length) },
      ],
    },
    {
      key: 'freshness',
      label: text('时效', 'Freshness'),
      status: freshnessStatus,
      keyValue: freshnessStatus === 'not_assessed'
        ? text('未评估', 'Not assessed')
        : text(`${freshness.fresh_document_count} 份新鲜`, `${freshness.fresh_document_count} fresh documents`),
      summary: freshnessStatus === 'not_assessed'
        ? text('没有可评估的来源发布时间，无法执行时效判断。', 'No source publication times are available for freshness assessment.')
        : text('时效只依据来源发布时间判定，不使用采集时间冒充发布时间。', 'Freshness uses source publication time only; collection time is never substituted.'),
      metrics: [
        { label: text('接近阈值', 'Approaching threshold'), value: String(freshness.aging_document_count) },
        { label: text('陈旧', 'Stale'), value: String(freshness.stale_document_count) },
        { label: text('未来 / 未知', 'Future / unknown'), value: `${freshness.future_document_count} / ${freshness.unknown_document_count}` },
      ],
    },
    {
      key: 'duplication',
      label: text('近重复与疑似转载', 'Near duplicates and suspected reposts'),
      status: duplicationStatus,
      keyValue: duplicationStatus === 'not_assessed'
        ? text('未评估', 'Not assessed')
        : text(`${duplication.collapsed_document_count} 份折叠`, `${duplication.collapsed_document_count} collapsed`),
      summary: english ? 'Duplicate and near-duplicate source documents are collapsed before aggregation.' : duplication.statement,
      metrics: [
        { label: text('完全相同', 'Exact duplicates'), value: String(duplication.exact_duplicate_document_count) },
        { label: text('近重复', 'Near duplicates'), value: String(duplication.near_duplicate_document_count) },
        { label: text('同源', 'Same origin'), value: String(duplication.same_origin_document_count) },
      ],
    },
    {
      key: 'grounding',
      label: text('引用完整性', 'Citation completeness'),
      status: groundingStatus,
      keyValue: formatEvidenceRatio(grounding.citation_coverage, english),
      summary: english ? 'Citation coverage is calculated from atomic claims that resolve to valid source excerpts.' : grounding.statement,
      metrics: [
        { label: text('完整事实', 'Complete claims'), value: String(grounding.complete_claim_count) },
        { label: text('部分有效', 'Partially valid'), value: String(grounding.partial_claim_count) },
        { label: text('缺失引用', 'Missing citations'), value: String(grounding.missing_claim_count) },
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

const findingDimensionLabelsEn: Record<string, string> = {
  NO_SOURCE_DOCUMENTS: 'Source ledger', SINGLE_INDEPENDENT_SOURCE: 'Cross-source corroboration', COMPARISON_TRUNCATED: 'Assessment scope', COMPARISON_TEXT_TRUNCATED: 'Near-duplicate comparison scope', TARGET_SKILLS_NOT_AVAILABLE: 'Cross-source corroboration', LOW_TRUST_ONLY: 'Configured source level', TRUSTED_SOURCE_SHORTFALL: 'Configured source level', PUBLISHED_AT_UNKNOWN: 'Freshness', STALE_SOURCE_DOCUMENTS: 'Freshness', FUTURE_PUBLISHED_AT: 'Freshness', CLEANING_NOISE_PRESENT: 'Cleaning noise', MISSING_CLEANING_RESULT: 'Cleaning noise', EXTRACTION_NOT_AVAILABLE: 'Citation completeness', CITATION_INCOMPLETE: 'Citation completeness', SKILL_REQUIREMENT_CONFLICT: 'Cross-source corroboration', NEAR_DUPLICATE_DOCUMENTS: 'Near duplicates and suspected reposts', SEMANTIC_VERIFICATION_NOT_ASSESSED: 'Semantic verification boundary',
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

const findingGuidanceEn: Record<string, string> = {
  NO_SOURCE_DOCUMENTS: 'Link real source documents and reload this artifact.', SINGLE_INDEPENDENT_SOURCE: 'Add a different independent source and manually verify its independence.', COMPARISON_TRUNCATED: 'Narrow the job scope and reassess.', COMPARISON_TEXT_TRUNCATED: 'Review truncated documents and use full text offline when necessary.', TARGET_SKILLS_NOT_AVAILABLE: 'Create target skills with real evidence relationships, then rerun corroboration.', LOW_TRUST_ONLY: 'Add independent sources configured at medium or high level and verify them manually.', TRUSTED_SOURCE_SHORTFALL: 'Add independent sources at policy-approved levels rather than same-origin reposts.', PUBLISHED_AT_UNKNOWN: 'Add the true publish time; do not substitute collection time.', STALE_SOURCE_DOCUMENTS: 'Add recent sources while retaining stale sources as historical comparison.', FUTURE_PUBLISHED_AT: 'Review timezone, entry accuracy, and authenticity for future publish times.', CLEANING_NOISE_PRESENT: 'Review cleaning warnings and removed duplicate excerpts.', MISSING_CLEANING_RESULT: 'Complete cleaning before assessing noise quality.', EXTRACTION_NOT_AVAILABLE: 'Complete traceable extraction before checking citation completeness.', CITATION_INCOMPLETE: 'Complete or remove atomic claims that do not resolve to valid excerpts.', SKILL_REQUIREMENT_CONFLICT: 'Confirm whether the skill is required or preferred and preserve the decision record.', NEAR_DUPLICATE_DOCUMENTS: 'Review independent source groups; do not treat near duplicates as plagiarism automatically.', SEMANTIC_VERIFICATION_NOT_ASSESSED: 'Manually review whether cited excerpts semantically support each atomic claim.',
}

export function getFindingDimensionLabel(finding: EvidenceQualityFinding, english = false): string {
  return (english ? findingDimensionLabelsEn : findingDimensionLabels)[finding.code] ?? (english ? 'Evidence quality' : '证据质量')
}

export function getFindingGuidance(finding: EvidenceQualityFinding, english = false): string {
  return (english ? findingGuidanceEn : findingGuidance)[finding.code] ?? (english ? 'Use the details to locate the source or atomic claim, then send it for manual review.' : '根据详情定位来源或原子事实，并转人工复核。')
}

export type EvidenceQualityErrorPresentation = {
  title: string
  message: string
  retryable: boolean
}

export function presentEvidenceQualityError(
  error: unknown,
  english = false,
): EvidenceQualityErrorPresentation {
  if (error instanceof ApiRequestError) {
    if (error.status === 404) {
      return {
        title: english ? 'JD score not found' : '未找到 JD 评分',
        message: english ? 'The job does not exist or is not readable in the current workspace.' : '该岗位不存在，或当前工作区无法读取该岗位。',
        retryable: false,
      }
    }
    if (error.status === 403) {
      return {
        title: english ? 'No access to JD score' : '无权查看 JD 评分',
        message: english ? 'The current workspace role cannot view this job score and evidence comparison.' : '当前工作区角色没有查看该岗位评分与证据对照的权限。',
        retryable: false,
      }
    }
    if (error.status === 0 || error.code === 'NETWORK_ERROR') {
      return {
        title: english ? 'JD score service unavailable' : 'JD 评分服务暂不可用',
        message: english ? 'Could not connect to the service. Check your network and reload.' : '无法连接服务，请检查网络后重新加载。',
        retryable: true,
      }
    }
    return {
      title: english ? 'Could not load JD score' : 'JD 评分读取失败',
      message: error.message,
      retryable: true,
    }
  }

  return {
    title: english ? 'Could not load JD score' : 'JD 评分读取失败',
    message: error instanceof Error ? error.message : (english ? 'The service returned an unknown error.' : '服务返回了未知错误。'),
    retryable: true,
  }
}
