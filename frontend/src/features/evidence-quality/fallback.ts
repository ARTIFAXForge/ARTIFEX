import type { JobDetail, JobSkill } from '../jobs/api.ts'
import type {
  ExtractionPayload,
  VisibleEvidenceClaim,
} from '../jobs/extractionApi.ts'
import type { JobGraphData, JsonObject } from '../graphs/types.ts'
import type {
  EvidenceClaimSupport,
  EvidenceQualityEvidenceExcerpt,
  EvidenceQualityReport,
  EvidenceRequirementType,
  EvidenceSourceType,
} from './types.ts'

const evidenceSourceTypes = new Set<EvidenceSourceType>([
  'job_board',
  'company_site',
  'public_dataset',
  'industry_report',
  'technical_community',
  'manual',
  'resume_sample',
])

function readString(record: JsonObject | null | undefined, key: string): string | null {
  const value = record?.[key]
  return typeof value === 'string' && value.trim() ? value.trim() : null
}

function readSourceType(record: JsonObject | null | undefined): EvidenceSourceType | undefined {
  const value = readString(record, 'source_type')
  return value && evidenceSourceTypes.has(value as EvidenceSourceType)
    ? value as EvidenceSourceType
    : undefined
}

function readGraphEvidenceExcerpts(
  graph: JobGraphData | null | undefined,
): EvidenceQualityEvidenceExcerpt[] {
  if (!graph || !Array.isArray(graph.evidences)) return []

  const excerpts = new Map<string, EvidenceQualityEvidenceExcerpt>()
  for (const edge of graph.evidences) {
    const evidenceId = readString(edge.evidence, 'evidence_id')
    const segmentId = readString(edge.evidence, 'segment_id')
    const textSpan = readString(edge.evidence, 'text_span')
    const sourceText = readString(edge.evidence, 'source_text')
    if (!evidenceId || !segmentId || (!textSpan && !sourceText)) continue

    excerpts.set(evidenceId, {
      evidence_id: evidenceId,
      segment_id: segmentId,
      raw_posting_id: readString(edge.evidence, 'raw_posting_id') ?? '未提供',
      text_span: textSpan ?? sourceText ?? '',
      ...(sourceText ? { source_text: sourceText } : {}),
      ...(readString(edge.source, 'source_id')
        ? { source_id: readString(edge.source, 'source_id') ?? undefined }
        : {}),
      ...(readString(edge.source, 'name')
        ? { source_name: readString(edge.source, 'name') ?? undefined }
        : {}),
      ...(readSourceType(edge.source)
        ? { source_type: readSourceType(edge.source) }
        : {}),
    })
  }
  return [...excerpts.values()]
}

function readVisibleEvidenceExcerpts(
  claims: VisibleEvidenceClaim[] | null | undefined,
): EvidenceQualityEvidenceExcerpt[] {
  if (!claims?.length) return []

  const excerpts = new Map<string, EvidenceQualityEvidenceExcerpt>()
  for (const claim of claims) {
    for (const evidence of claim.evidence) {
      excerpts.set(evidence.evidence_id, {
        evidence_id: evidence.evidence_id,
        segment_id: evidence.segment_id,
        raw_posting_id: '未提供',
        text_span: evidence.text_span || evidence.source_text,
        source_text: evidence.source_text,
      })
    }
  }
  return [...excerpts.values()]
}

function createClaim(
  claimId: string,
  claimType: EvidenceClaimSupport['claim_type'],
  text: string,
  requirementType: EvidenceRequirementType | null = null,
  evidenceIds: string[] = [],
  evidenceById: Map<string, EvidenceQualityEvidenceExcerpt> = new Map(),
): EvidenceClaimSupport {
  const matchedExcerpts = evidenceIds
    .map((evidenceId) => evidenceById.get(evidenceId))
    .filter((excerpt): excerpt is EvidenceQualityEvidenceExcerpt => excerpt !== undefined)
  const referencedSegmentIds = [...new Set(matchedExcerpts.map((excerpt) => excerpt.segment_id))]
  const validEvidenceCount = matchedExcerpts.length

  return {
    claim_id: claimId,
    claim_type: claimType,
    text,
    requirement_type: requirementType,
    citation_status: evidenceIds.length === 0
      ? 'missing'
      : validEvidenceCount === evidenceIds.length
        ? 'complete'
        : validEvidenceCount > 0
          ? 'partial'
          : 'missing',
    referenced_segment_ids: referencedSegmentIds,
    valid_segment_ids: referencedSegmentIds,
    referenced_evidence_count: evidenceIds.length,
    valid_evidence_count: validEvidenceCount,
    independent_support_count: 0,
    required_support_count: 0,
    preferred_support_count: 0,
    supporting_source_groups: [],
    required_source_groups: [],
    preferred_source_groups: [],
    requirement_conflict: false,
  }
}

function createSkillClaims(
  skills: JobSkill[],
  requirementType: EvidenceRequirementType,
  evidenceById: Map<string, EvidenceQualityEvidenceExcerpt>,
): EvidenceClaimSupport[] {
  return skills.map((skill) => createClaim(
    `visible-skill-${requirementType}-${skill.skill_id}`,
    'skill',
    skill.skill_name,
    requirementType,
    skill.evidence_ids,
    evidenceById,
  ))
}

export function buildVisibleEvidenceReport(
  job: JobDetail,
  graph: JobGraphData | null = null,
  extraction: ExtractionPayload | null = null,
  visibleEvidenceClaims: VisibleEvidenceClaim[] | null = null,
): EvidenceQualityReport {
  const evidenceById = new Map<string, EvidenceQualityEvidenceExcerpt>()
  for (const excerpt of [
    ...readGraphEvidenceExcerpts(graph),
    ...readVisibleEvidenceExcerpts(visibleEvidenceClaims),
  ]) {
    evidenceById.set(excerpt.evidence_id, excerpt)
  }
  const evidenceExcerpts = [...evidenceById.values()]
  const claims: EvidenceClaimSupport[] = visibleEvidenceClaims?.length
    ? visibleEvidenceClaims.map((claim, index) => createClaim(
      `visible-${claim.claim_type}-${index + 1}`,
      claim.claim_type,
      claim.text,
      claim.requirement_type,
      claim.evidence.map((evidence) => evidence.evidence_id),
      evidenceById,
    ))
    : [
        createClaim('visible-title', 'title', job.job_name),
        createClaim('visible-field', 'field', job.field_name || job.field),
        createClaim('visible-level', 'level', job.level),
        createClaim(
          'visible-definition',
          'definition',
          job.definition,
          null,
          extraction?.definition.evidence_ids ?? [],
          evidenceById,
        ),
        ...job.core_responsibilities.map((text, index) => (
          createClaim(
            `visible-responsibility-${index + 1}`,
            'responsibility',
            text,
            null,
            extraction?.responsibilities[index]?.evidence_ids ?? [],
            evidenceById,
          )
        )),
        ...createSkillClaims(job.required_skills, 'required', evidenceById),
        ...createSkillClaims(job.preferred_skills, 'preferred', evidenceById),
        ...job.application_scenarios.map((text, index) => (
          createClaim(
            `visible-scenario-${index + 1}`,
            'scenario',
            text,
            null,
            extraction?.application_scenarios[index]?.evidence_ids ?? [],
            evidenceById,
          )
        )),
      ]
  const referencedClaims = claims.filter((claim) => claim.referenced_evidence_count > 0)
  const completeClaims = referencedClaims.filter((claim) => claim.citation_status === 'complete')
  const partialClaims = referencedClaims.filter((claim) => claim.citation_status === 'partial')
  const missingClaims = claims.filter((claim) => claim.citation_status === 'missing')
  const skillCount = job.required_skills.length + job.preferred_skills.length
  const hasOriginalText = evidenceExcerpts.some((excerpt) => excerpt.source_text)

  return {
    report_mode: 'job_detail_fallback',
    jd_quality: job.quality_scores,
    job_id: job.job_id,
    job_version_id: job.job_version_id,
    job_name: job.job_name,
    job_context: {
      field: job.field,
      field_name: job.field_name,
      level: job.level,
      status: job.status,
      published_at: job.published_at,
      updated_at: job.updated_at,
    },
    generated_at: new Date().toISOString(),
    status: 'insufficient_evidence',
    overall_score: null,
    summary: {
      headline: '岗位详情已读取，证据审计数据缺失。',
      source_statement: hasOriginalText
        ? `当前岗位有 ${skillCount} 项技能关系，已展示 ${evidenceExcerpts.length} 个证据原文片段；完整来源台账和清洗结果未返回。`
        : `当前岗位有 ${skillCount} 项技能关系，其中 ${referencedClaims.length} 项含 evidence_id；证据原文和完整来源台账未返回。`,
      grounding_statement: hasOriginalText
        ? '已展示证据原文，但尚未执行语义支持核验，原文存在不等于声明成立。'
        : 'evidence_id 尚未核验，不能据此判断引用完整或事实正确。',
    },
    scope: {
      normalized_name: job.normalized_name,
      field: job.field_name || job.field,
      level: job.level,
      peer_job_count: 0,
      document_count: 0,
      evaluated_document_count: 0,
      source_count: 0,
      evaluated_source_count: 0,
      independent_source_count: 0,
    },
    dimensions: {
      cross_source: {
        target_skill_count: skillCount,
        corroborated_skill_count: 0,
        single_source_skill_count: 0,
        unsupported_skill_count: 0,
        requirement_conflict_count: 0,
        trusted_independent_source_count: 0,
        low_trust_only: false,
        missing_is_negative_evidence: false,
      },
      noise: {
        segment_count: 0,
        removed_duplicate_count: 0,
        warning_count: 0,
        penalized_warning_count: 0,
        noisy_document_count: 0,
        missing_result_document_count: 0,
        warning_counts: {},
        score: 0,
      },
      freshness: {
        fresh_document_count: 0,
        aging_document_count: 0,
        stale_document_count: 0,
        future_document_count: 0,
        unknown_document_count: 0,
        latest_published_at: null,
        basis: 'published_at_only',
      },
      duplication: {
        exact_duplicate_document_count: 0,
        near_duplicate_document_count: 0,
        same_origin_document_count: 0,
        collapsed_document_count: 0,
        statement: '后端未暴露原始文档，当前未执行重复或疑似转载比较。',
      },
      grounding: {
        assessment: evidenceExcerpts.length > 0 ? 'partial' : 'not_available',
        total_claim_count: claims.length,
        complete_claim_count: completeClaims.length,
        partial_claim_count: partialClaims.length,
        missing_claim_count: missingClaims.length,
        citation_coverage: null,
        semantic_verification: 'not_assessed',
        statement: hasOriginalText
          ? '已读取图谱返回的证据原文；尚未验证原文是否足以支持对应声明。'
          : '仅保留岗位详情返回的 evidence_id 数量；无法验证对应片段是否存在或是否支持声明。',
      },
    },
    claim_support: claims,
    evidence_excerpts: evidenceExcerpts,
    sources: [],
    findings: [
      {
        code: 'EVIDENCE_AUDIT_API_UNAVAILABLE',
        severity: 'critical',
        title: '缺少证据质量审计数据',
        detail: hasOriginalText
          ? '已展示岗位图谱返回的证据原文，但未执行完整的来源、清洗、时效和重复审计。'
          : '岗位详情不含来源、原文和清洗结果，无法执行证据审计。',
        claim_ids: claims.map((claim) => claim.claim_id),
        raw_posting_ids: [],
      },
      ...(referencedClaims.length > 0 && !hasOriginalText ? [{
        code: 'EVIDENCE_IDS_UNVERIFIED',
        severity: 'warning' as const,
        title: '证据编号尚未核验',
        detail: `${referencedClaims.length} 项声明含 evidence_id，但未返回片段和来源，暂不能判定引用完整性。`,
        claim_ids: referencedClaims.map((claim) => claim.claim_id),
        raw_posting_ids: [],
      }] : []),
    ],
    policy: {
      policy_version: 'frontend-visible-evidence/1.0',
      near_duplicate_threshold: 0,
      shingle_size: 0,
      max_documents: 0,
      max_comparison_characters: 0,
      comparison_text_truncated_document_count: 0,
      comparison_truncated: false,
      freshness_fresh_days: 0,
      freshness_stale_days: 0,
      reliable_min_independent_sources: 0,
      reliable_trust_levels: [],
      non_penalized_cleaning_warnings: [],
      score_interpretation: '未运行服务端证据质量策略，因此不提供分数。',
      noise_interpretation: '未取得清洗结果，不把缺失数据解释为无噪声。',
      trust_level_interpretation: '未取得来源可信度，不进行来源评级。',
      missing_cleaning_result_interpretation: '清洗结果不可见，所有噪声结论均保持未评估。',
      duplication_interpretation: '未取得原始文本，不执行精确或近重复比较。',
      threshold_interpretation: '本地降级视图不应用质量阈值。',
    },
  }
}
