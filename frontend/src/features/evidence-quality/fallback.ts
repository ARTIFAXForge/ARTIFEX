import type { JobDetail, JobSkill } from '../jobs/api.ts'
import type {
  EvidenceClaimSupport,
  EvidenceQualityReport,
  EvidenceRequirementType,
} from './types.ts'

function createClaim(
  claimId: string,
  claimType: EvidenceClaimSupport['claim_type'],
  text: string,
  requirementType: EvidenceRequirementType | null = null,
  evidenceIds: string[] = [],
): EvidenceClaimSupport {
  return {
    claim_id: claimId,
    claim_type: claimType,
    text,
    requirement_type: requirementType,
    citation_status: 'missing',
    referenced_segment_ids: [],
    valid_segment_ids: [],
    referenced_evidence_count: evidenceIds.length,
    valid_evidence_count: 0,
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
): EvidenceClaimSupport[] {
  return skills.map((skill) => createClaim(
    `visible-skill-${requirementType}-${skill.skill_id}`,
    'skill',
    skill.skill_name,
    requirementType,
    skill.evidence_ids,
  ))
}

export function buildVisibleEvidenceReport(job: JobDetail): EvidenceQualityReport {
  const claims: EvidenceClaimSupport[] = [
    createClaim('visible-title', 'title', job.job_name),
    createClaim('visible-field', 'field', job.field),
    createClaim('visible-level', 'level', job.level),
    createClaim('visible-definition', 'definition', job.definition),
    ...job.core_responsibilities.map((text, index) => (
      createClaim(`visible-responsibility-${index + 1}`, 'responsibility', text)
    )),
    ...createSkillClaims(job.required_skills, 'required'),
    ...createSkillClaims(job.preferred_skills, 'preferred'),
    ...job.application_scenarios.map((text, index) => (
      createClaim(`visible-scenario-${index + 1}`, 'scenario', text)
    )),
  ]
  const referencedClaims = claims.filter((claim) => claim.referenced_evidence_count > 0)
  const skillCount = job.required_skills.length + job.preferred_skills.length

  return {
    report_mode: 'job_detail_fallback',
    job_id: job.job_id,
    job_version_id: job.job_version_id,
    job_name: job.job_name,
    generated_at: new Date().toISOString(),
    status: 'insufficient_evidence',
    overall_score: null,
    summary: {
      headline: '已读取岗位可见证据引用，但后端未提供跨来源质量审计结果。',
      source_statement: `当前岗位暴露 ${skillCount} 项技能关系，其中 ${referencedClaims.length} 项声明带有 evidence_id；来源、原文和清洗结果不可见。`,
      grounding_statement: '本页没有把 evidence_id 当作已验证证据，也没有在浏览器中推断时效、噪声、转载或事实真伪。',
    },
    scope: {
      normalized_name: job.normalized_name,
      field: job.field,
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
        assessment: 'not_available',
        total_claim_count: claims.length,
        complete_claim_count: 0,
        partial_claim_count: referencedClaims.length,
        missing_claim_count: claims.length - referencedClaims.length,
        citation_coverage: null,
        semantic_verification: 'not_assessed',
        statement: '仅保留岗位详情返回的 evidence_id 数量；无法验证对应片段是否存在或是否支持声明。',
      },
    },
    claim_support: claims,
    evidence_excerpts: [],
    sources: [],
    findings: [
      {
        code: 'EVIDENCE_AUDIT_API_UNAVAILABLE',
        severity: 'critical',
        title: '缺少证据质量审计数据',
        detail: '当前后端基线没有岗位证据质量专用接口；多源佐证、清洗噪声、发布时间、近重复与引用片段均无法从现有岗位详情恢复。',
        claim_ids: claims.map((claim) => claim.claim_id),
        raw_posting_ids: [],
      },
      ...(referencedClaims.length > 0 ? [{
        code: 'EVIDENCE_IDS_UNVERIFIED',
        severity: 'warning' as const,
        title: '证据编号尚未核验',
        detail: `${referencedClaims.length} 项声明包含 evidence_id，但当前接口未返回证据片段和来源，不能据此判断引用完整或事实正确。`,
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
