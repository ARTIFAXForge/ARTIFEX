import { Fragment, useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  BadgeCheck,
  CircleAlert,
  CircleHelp,
  FileCheck2,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  TriangleAlert,
} from 'lucide-react'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
} from '../../components/workspace/ResourceWorkspace'
import {
  getJob,
  type GeneratedJobQualityScores,
  type JobDetail,
  type JobQualityScores,
  type ReviewStatus,
} from '../jobs/api.ts'
import { getJobEvidenceQuality, getJobQualityReasons } from './api'
import {
  citationStatusLabels,
  citationStatusLabelsEn,
  claimTypeLabels,
  claimTypeLabelsEn,
  duplicateClassificationLabels,
  duplicateClassificationLabelsEn,
  evidenceStatusLabels,
  evidenceStatusLabelsEn,
  evidenceStatusTones,
  findingSeverityLabels,
  findingSeverityLabelsEn,
  formatEvidenceDateTime,
  formatEvidenceField,
  formatEvidenceLevel,
  formatEvidenceRatio,
  formatEvidenceScore,
  formatEvidenceSourceType,
  formatRequirementType,
  formatTrustLevel,
  formatJdScore,
  freshnessLabels,
  freshnessLabelsEn,
  getFindingDimensionLabel,
  getFindingGuidance,
  getReportAssessmentCoverage,
  getSafeSourceUrl,
  jdQualityMissingDimensionLabels,
  jdQualityMissingDimensionLabelsEn,
  jdQualityStatusLabels,
  jdQualityStatusLabelsEn,
  jdQualityStatusTones,
  presentJdQualityDimensions,
  presentEvidenceDimensions,
  presentEvidenceQualityError,
  type EvidenceQualityErrorPresentation,
} from './presentation'
import type {
  EvidenceAssessmentStatus,
  EvidenceQualityJobContext,
  EvidenceQualityReport,
  JobQualityContentRelation,
  JobQualityReasonDimensionDetail,
  JobQualityReasonDimensionKey,
  JobQualityReasons,
} from './types'
import './EvidenceQualityPage.css'
import { useUiLanguage } from '../../i18n/uiLanguage'

type EvidenceQualityPageProps = {
  jobId: string
  onBack: () => void
}

type PageState =
  | { status: 'loading'; requestKey: string }
  | { status: 'success'; requestKey: string; data: EvidenceQualityReport }
  | { status: 'generated'; requestKey: string; data: JobDetail }
  | { status: 'error'; requestKey: string; error: EvidenceQualityErrorPresentation }

function StatusIcon({ status }: { status: EvidenceAssessmentStatus }) {
  if (status === 'reliable') return <BadgeCheck size={18} aria-hidden="true" />
  if (status === 'review_required') return <TriangleAlert size={18} aria-hidden="true" />
  if (status === 'insufficient_evidence') return <CircleAlert size={18} aria-hidden="true" />
  return <CircleHelp size={18} aria-hidden="true" />
}

function AssessmentStatus({ status }: { status: EvidenceAssessmentStatus }) {
  const { english } = useUiLanguage()
  return (
    <span className={`evidence-quality-status evidence-quality-status--${evidenceStatusTones[status]}`}>
      <StatusIcon status={status} />
      {(english ? evidenceStatusLabelsEn : evidenceStatusLabels)[status]}
    </span>
  )
}

function JdScoreStatus({
  status,
}: {
  status: JobQualityScores['score_status']
}) {
  const { english } = useUiLanguage()
  const Icon = status === 'scored'
    ? BadgeCheck
    : status === 'not_assessed'
      ? CircleHelp
      : TriangleAlert
  const tone = jdQualityStatusTones[status]

  return (
    <span className={`evidence-quality-status evidence-quality-status--${tone}`}>
      <Icon size={18} aria-hidden="true" />
      {(english ? jdQualityStatusLabelsEn : jdQualityStatusLabels)[status]}
    </span>
  )
}

const observedStatusLabels: Record<JobQualityScores['observed_status'], string> = {
  active: '在招',
  inactive: '未在招',
  closed: '已关闭',
  unknown: '未知',
}

const observedStatusLabelsEn: typeof observedStatusLabels = {
  active: 'Active', inactive: 'Inactive', closed: 'Closed', unknown: 'Unknown',
}

const jobStatusLabels: Record<ReviewStatus, string> = {
  draft: '草稿',
  needs_review: '待审核',
  approved: '已批准',
  rejected: '已驳回',
  published: '已发布',
  archived: '已归档',
}

const jobStatusLabelsEn: typeof jobStatusLabels = {
  draft: 'Draft', needs_review: 'Needs review', approved: 'Approved', rejected: 'Rejected', published: 'Published', archived: 'Archived',
}

function formatScoreField(
  field: string | null | undefined,
  fieldName: string | null | undefined,
  english = false,
): string {
  const normalizedField = field?.trim() ?? ''
  const normalizedName = fieldName?.trim() ?? ''
  const candidate = normalizedName && normalizedName !== normalizedField
    ? normalizedName
    : normalizedField
  if (!candidate) return english ? 'Not provided' : '未提供'

  const formatted = formatEvidenceField(candidate, english)
  return english || formatted !== candidate || /[\u3400-\u9fff]/u.test(candidate)
    ? formatted
    : '未提供'
}

function formatScoreLevel(value: string | null | undefined, english = false): string {
  if (!value) return english ? 'Not provided' : '未提供'
  const formatted = formatEvidenceLevel(value, english)
  return english || formatted !== value ? formatted : '未提供'
}

function formatScoreStatus(value: string | null | undefined, english = false): string {
  const fallback = english ? 'Not provided' : '未提供'
  return value ? (english ? jobStatusLabelsEn : jobStatusLabels)[value as ReviewStatus] ?? fallback : fallback
}

const jdReasonSeverityLabels = {
  info: '提示',
  minor: '轻微问题',
  major: '主要问题',
  critical: '严重问题',
} as const

const jdReasonSeverityLabelsEn: Record<keyof typeof jdReasonSeverityLabels, string> = {
  info: 'Information', minor: 'Minor issue', major: 'Major issue', critical: 'Critical issue',
}

const jdReasonSourceLabels = {
  rule: '规则',
  llm: '模型评估',
  status_classifier: '状态判断',
  human: '人工复核',
} as const

const jdReasonSourceLabelsEn: Record<keyof typeof jdReasonSourceLabels, string> = {
  rule: 'Rule', llm: 'Model assessment', status_classifier: 'Status classifier', human: 'Manual review',
}

const jdContentRelationLabels = {
  UNIQUE_WITHIN_CORPUS: '跨源未见复用',
  EXACT_CONTENT_DUPLICATE: '核心内容完全一致',
  SAME_POSTING_REPOST: '同岗位重复发布',
  REVISION_OF: '内容修订关系',
  TEMPLATE_SIMILAR_TO: '同企业内容复用',
  CONTENT_DERIVED_FROM_CANDIDATE: '跨岗位内容复用',
  UNRELATED: '无关内容',
  INCONCLUSIVE: '高相似但方向未定',
} as const

const jdContentRelationLabelsEn: Record<keyof typeof jdContentRelationLabels, string> = {
  UNIQUE_WITHIN_CORPUS: 'No cross-source reuse detected', EXACT_CONTENT_DUPLICATE: 'Core content is identical', SAME_POSTING_REPOST: 'Same job reposted', REVISION_OF: 'Content revision', TEMPLATE_SIMILAR_TO: 'Same-company content reuse', CONTENT_DERIVED_FROM_CANDIDATE: 'Cross-job content reuse', UNRELATED: 'Unrelated content', INCONCLUSIVE: 'Highly similar; direction unknown',
}

const jdContentRelationDirectionLabels = {
  current_is_source: '当前 JD 发布时间更早',
  current_is_derived: '当前 JD 发布时间更晚',
  undirected: '无法确认来源方向',
} as const

const jdContentRelationDirectionLabelsEn: Record<keyof typeof jdContentRelationDirectionLabels, string> = {
  current_is_source: 'Current JD was published earlier', current_is_derived: 'Current JD was published later', undirected: 'Source direction cannot be confirmed',
}

function JdContentRelationPosting({
  label,
  relation,
  side,
}: {
  label: string
  relation: JobQualityContentRelation
  side: 'current' | 'counterpart'
}) {
  const { english, text } = useUiLanguage()
  const posting = relation[side]
  const evidence = side === 'current'
    ? relation.current_evidence
    : relation.counterpart_evidence
  const safeSourceUrl = getSafeSourceUrl(posting.source_url)
  const sourceTypeLabel = formatEvidenceSourceType(posting.source_type, english)

  return (
    <section className="jd-content-relation__posting" aria-label={label}>
      <span className="jd-content-relation__posting-label">{label}</span>
      <strong>{posting.title}</strong>
      {posting.company && <small>{posting.company}</small>}
      <dl>
        <div>
          <dt>{text('来源', 'Source')}</dt>
          <dd>
            {safeSourceUrl ? (
              <a href={safeSourceUrl} target="_blank" rel="noopener noreferrer">
                {posting.source_name}
              </a>
            ) : posting.source_name}
            {sourceTypeLabel !== posting.source_name && <small>{sourceTypeLabel}</small>}
          </dd>
        </div>
        <div>
          <dt>{text('发布时间', 'Published')}</dt>
          <dd>{formatEvidenceDateTime(posting.published_at, english)}</dd>
        </div>
        <div>
          <dt>{text('采集时间', 'Collected')}</dt>
          <dd>{formatEvidenceDateTime(posting.collected_at, english)}</dd>
        </div>
      </dl>
      {evidence.length > 0 ? (
        <div className="jd-content-relation__evidence">
          <span>{text('匹配原文', 'Matched source text')}</span>
          {evidence.map((item, index) => (
            <blockquote key={`${side}-${index}`}>{item.text}</blockquote>
          ))}
        </div>
      ) : (
        <p className="jd-score-panel__reason-muted">{text('未返回可展示的匹配原文。', 'No matched source text is available.')}</p>
      )}
    </section>
  )
}

function JdContentRelations({
  detail,
}: {
  detail: JobQualityReasonDimensionDetail
}) {
  const { english, text } = useUiLanguage()
  const relationLabels = english ? jdContentRelationLabelsEn : jdContentRelationLabels
  const directionLabels = english ? jdContentRelationDirectionLabelsEn : jdContentRelationDirectionLabels
  return (
    <section className="jd-content-relations" aria-label={text('跨源内容复用证据', 'Cross-source content reuse evidence')}>
      <div className="jd-content-relations__heading">
        <div>
          <strong>{text('跨源内容复用证据', 'Cross-source content reuse evidence')}</strong>
          <p>{text('同一数据源内的重复、重发和版本记录只做去重治理，不判定为内容复用风险。', 'Duplicates, reposts, and revisions within one data source are deduplicated but are not classified as content reuse risk.')}</p>
        </div>
        <span>{text(`${detail.relation_total} 组`, `${detail.relation_total} groups`)}</span>
      </div>
      {detail.relations.length === 0 ? (
        <p className="jd-score-panel__reason-muted">{text('本次语料快照未检出可展示的跨数据源高相似关系。', 'No displayable high-similarity cross-source relationships were detected in this corpus snapshot.')}</p>
      ) : (
        <div className="jd-content-relations__list">
          {detail.relations.map((relation, index) => (
            <article
              className="jd-content-relation"
              key={`${relation.counterpart.source_name}-${relation.counterpart.title}-${index}`}
            >
              <div className="jd-content-relation__heading">
                <div>
                  <strong>{relationLabels[relation.relation_type]}</strong>
                  <span>{directionLabels[relation.direction]}</span>
                </div>
                <span>{relation.status === 'auto_supported' ? text('规则已支持', 'Rule-supported') : text('来源方向未确认', 'Source direction unconfirmed')}</span>
              </div>
              <p>{relation.explanation}</p>
              <dl className="jd-content-relation__metrics">
                <div><dt>{text('匹配片段占比', 'Matched excerpt ratio')}</dt><dd>{formatEvidenceRatio(relation.copied_span_ratio, english)}</dd></div>
                <div><dt>5-gram {text('重合', 'overlap')}</dt><dd>{formatEvidenceRatio(relation.ngram_jaccard, english)}</dd></div>
                <div><dt>{text('语义召回', 'Semantic similarity')}</dt><dd>{formatEvidenceRatio(relation.semantic_similarity, english)}</dd></div>
                <div><dt>{text('时间方向置信度', 'Chronology confidence')}</dt><dd>{formatEvidenceRatio(relation.chronology_confidence, english)}</dd></div>
                <div><dt>{text('模板内容占比', 'Template overlap')}</dt><dd>{formatEvidenceRatio(relation.template_overlap_ratio, english)}</dd></div>
                <div><dt>{text('方向性复用风险', 'Directional reuse risk')}</dt><dd>{formatJdScore(relation.directional_derivation_risk_score, english)}</dd></div>
              </dl>
              <div className="jd-content-relation__comparison">
                <JdContentRelationPosting label={text('当前 JD', 'Current JD')} relation={relation} side="current" />
                <JdContentRelationPosting label={text('对照 JD', 'Comparison JD')} relation={relation} side="counterpart" />
              </div>
            </article>
          ))}
        </div>
      )}
      {detail.relation_has_more && (
        <p className="jd-score-panel__reason-muted">{text('还有更多跨源关系，本次仅显示当前页。', 'More cross-source relationships are available; only the current page is shown.')}</p>
      )}
    </section>
  )
}

type JdReasonDetailCacheEntry = {
  cacheKey: string
  detail: JobQualityReasonDimensionDetail
}

type JdReasonPanelState = {
  requestKey: string
  summary: JobQualityReasons | null
  error: string | null
}

function JdScorePanel({
  jobId,
  report,
  scores,
  compact = false,
}: {
  jobId: string
  report: EvidenceQualityReport
  scores: JobQualityScores | null | undefined
  compact?: boolean
}) {
  const { english, text } = useUiLanguage()
  const scoreEvaluationId = scores?.snapshot_evaluation_id ?? null
  const reasonRequestKey = `${jobId}:${scoreEvaluationId ?? 'none'}`
  const [reasonState, setReasonState] = useState<JdReasonPanelState>(() => ({
    requestKey: reasonRequestKey,
    summary: null,
    error: null,
  }))
  const [expandedDimension, setExpandedDimension] = useState<JobQualityReasonDimensionKey | null>(null)
  const [detailsByDimension, setDetailsByDimension] = useState<
    Partial<Record<JobQualityReasonDimensionKey, JdReasonDetailCacheEntry>>
  >({})
  const [loadingDimension, setLoadingDimension] = useState<JobQualityReasonDimensionKey | null>(null)
  const detailRequestRef = useRef<AbortController | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    detailRequestRef.current?.abort()
    detailRequestRef.current = null

    void getJobQualityReasons(jobId, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) {
          setReasonState({ requestKey: reasonRequestKey, summary: data, error: null })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setReasonState({
            requestKey: reasonRequestKey,
            summary: null,
            error: error instanceof Error ? error.message : text('评分原因暂时无法读取。', 'Score reasons are temporarily unavailable.'),
          })
        }
      })

    return () => {
      controller.abort()
      detailRequestRef.current?.abort()
    }
  }, [jobId, reasonRequestKey, text])

  const isCurrentJobState = reasonState.requestKey === reasonRequestKey
  const reasonSummary = isCurrentJobState ? reasonState.summary : null
  const reasonError = isCurrentJobState ? reasonState.error : null
  const visibleExpandedDimension = isCurrentJobState ? expandedDimension : null
  const visibleLoadingDimension = isCurrentJobState ? loadingDimension : null
  const dimensions = presentJdQualityDimensions(scores, english)
  const overallScore = scores?.jd_overall_score ?? null
  const snapshotScore = scores?.jd_snapshot_quality_score ?? null
  const headlineScore = overallScore ?? snapshotScore
  const headlineLabel = overallScore === null && snapshotScore !== null
    ? text('JD 快照分', 'JD snapshot score')
    : text('JD 综合分', 'JD overall score')
  const scoreStatus = scores?.score_status ?? 'not_assessed'
  const context: EvidenceQualityJobContext | undefined = report.job_context
  const reasonCacheBase = reasonSummary
    ? `${reasonSummary.job_version_id}:${reasonSummary.evaluation_id ?? 'none'}`
    : null

  const loadDimensionDetail = (dimension: JobQualityReasonDimensionKey) => {
    if (isCurrentJobState && expandedDimension === dimension) {
      detailRequestRef.current?.abort()
      setExpandedDimension(null)
      setLoadingDimension(null)
      return
    }

    setExpandedDimension(dimension)
    const cached = detailsByDimension[dimension]
    if (cached && reasonCacheBase && cached.cacheKey === reasonCacheBase) return

    detailRequestRef.current?.abort()
    const controller = new AbortController()
    detailRequestRef.current = controller
    setLoadingDimension(dimension)

    void getJobQualityReasons(jobId, {
      dimension,
      limit: 10,
      offset: 0,
      includeEvidence: true,
      signal: controller.signal,
    })
      .then((data) => {
        if (controller.signal.aborted) return
        if (data.detail) {
          setDetailsByDimension((current) => ({
            ...current,
            [dimension]: {
              cacheKey: `${data.job_version_id}:${data.evaluation_id ?? 'none'}`,
              detail: data.detail,
            },
          }))
        }
        setLoadingDimension(null)
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setLoadingDimension(null)
          setReasonState({
            requestKey: reasonRequestKey,
            summary: reasonSummary,
            error: error instanceof Error ? error.message : text('评分原因暂时无法读取。', 'Score reasons are temporarily unavailable.'),
          })
        }
      })
  }

  return (
    <section className="jd-score-panel" aria-labelledby="jd-score-heading">
      <div className="jd-score-panel__summary">
        <div className="evidence-quality-section-heading">
          <div>
            <span className="jd-score-panel__eyebrow">{text('JD 质量模型', 'JD quality model')}</span>
            <h2 id="jd-score-heading">{text('JD 综合评分', 'JD overall score')}</h2>
          </div>
          <JdScoreStatus status={scoreStatus} />
        </div>

        <div
          className="jd-score-panel__headline"
          aria-label={`${headlineLabel} ${formatJdScore(headlineScore, english)}`}
        >
          <span className="jd-score-panel__headline-label">{headlineLabel}</span>
          <div className="jd-score-panel__headline-value">
            <strong>{formatJdScore(headlineScore, english)}</strong>
            <span>/ 100</span>
          </div>
        </div>
        <p className="jd-score-panel__interpretation">
          {scores
            ? scoreStatus === 'expired'
              ? text('综合分已过期，分项结果仍可复核。', 'The overall score has expired; dimension scores remain reviewable.')
              : scoreStatus === 'partial'
                ? text(`缺少${scores.missing_dimensions.map((dimension) => jdQualityMissingDimensionLabels[dimension]).join('、')}数据，综合分暂不生成。`, `Missing ${scores.missing_dimensions.map((dimension) => jdQualityMissingDimensionLabelsEn[dimension]).join(', ')} data; the overall score is not generated.`)
                : text('五维分数齐全，可用于后续抽取与治理。', 'All five dimension scores are available for downstream extraction and governance.')
            : text('尚无可用评分。', 'No score is available yet.')}
        </p>

        <dl className="jd-score-panel__meta">
          <div>
            <dt>{text('领域', 'Field')}</dt>
            <dd>{formatScoreField(context?.field ?? report.scope.field, context?.field_name, english)}</dd>
          </div>
          <div>
            <dt>{text('层级', 'Level')}</dt>
            <dd>{formatScoreLevel(context?.level ?? report.scope.level, english)}</dd>
          </div>
          <div>
            <dt>{text('状态', 'Status')}</dt>
            <dd>{formatScoreStatus(context?.status, english)}</dd>
          </div>
          <div>
            <dt>{text('发布时间', 'Published')}</dt>
            <dd>
              <time dateTime={context?.published_at ?? undefined}>
                {formatEvidenceDateTime(context?.published_at ?? null, english)}
              </time>
            </dd>
          </div>
          <div>
            <dt>{text('更新时间', 'Updated')}</dt>
            <dd>
              <time dateTime={context?.updated_at ?? undefined}>
                {formatEvidenceDateTime(context?.updated_at ?? null, english)}
              </time>
            </dd>
          </div>
          <div>
            <dt>{text('静态快照分', 'Static snapshot score')}</dt>
            <dd>{formatJdScore(scores?.jd_snapshot_quality_score, english)}</dd>
          </div>
          <div>
            <dt>{text('评分时间', 'Scored at')}</dt>
            <dd>{formatEvidenceDateTime(scores?.score_as_of ?? null, english)}</dd>
          </div>
          <div>
            <dt>{text('有效至', 'Valid until')}</dt>
            <dd>{formatEvidenceDateTime(scores?.valid_until ?? null, english)}</dd>
          </div>
          <div>
            <dt>{text('岗位状态观察', 'Observed job status')}</dt>
            <dd>{scores ? (english ? observedStatusLabelsEn : observedStatusLabels)[scores.observed_status] : text('未提供', 'Not provided')}</dd>
          </div>
        </dl>
      </div>

      <div className="jd-score-panel__breakdown">
        <div className="jd-score-panel__breakdown-heading">
          <h3>{text('评分构成', 'Score breakdown')}</h3>
          {!compact && <p>{text('综合分权重固定为 20% / 30% / 20% / 15% / 15%。', 'Overall score weights are fixed at 20% / 30% / 20% / 15% / 15%.')}</p>}
        </div>
        <div className="jd-score-panel__dimensions" role="list">
          {dimensions.map((dimension) => {
            const summary = reasonSummary?.dimensions.find(
              (item) => item.key === dimension.reasonKey,
            )
            const isExpanded = visibleExpandedDimension === dimension.reasonKey
            const cached = detailsByDimension[dimension.reasonKey]
            const detail = cached && reasonCacheBase && cached.cacheKey === reasonCacheBase
              ? cached.detail
              : null
            const detailId = `jd-quality-reason-${dimension.reasonKey}`

            return (
              <div className="jd-score-panel__dimension" key={dimension.key} role="listitem">
                <button
                  className="jd-score-panel__dimension-toggle"
                  type="button"
                  aria-expanded={isExpanded}
                  aria-controls={detailId}
                  onClick={() => loadDimensionDetail(dimension.reasonKey)}
                >
                  <span className="jd-score-panel__dimension-name">
                    <strong>{dimension.label}</strong>
                    <span>{dimension.weight}</span>
                  </span>
                  <strong className="jd-score-panel__dimension-value">
                    {formatJdScore(dimension.value, english)}
                  </strong>
                  <span className="jd-score-panel__dimension-action">
                    {isExpanded ? text('收起评分原因', 'Hide score reasons') : text('查看评分原因', 'View score reasons')}
                  </span>
                </button>
              <div className="jd-score-panel__meter-wrap">
                <div
                  className="jd-score-panel__meter"
                  role="progressbar"
                  aria-label={`${dimension.label} ${formatJdScore(dimension.value, english)}`}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  {...(dimension.value === null
                    ? { 'aria-valuetext': text('未评分', 'Not scored') }
                    : { 'aria-valuenow': dimension.value })}
                >
                  <span style={{ inlineSize: `${dimension.value ?? 0}%` }} />
                </div>
                <small>{summary?.summary ?? dimension.description}</small>
              </div>
                {isExpanded && (
                  <div
                    className="jd-score-panel__reason-detail"
                    id={detailId}
                    role="region"
                    aria-label={text(`${dimension.label}评分原因`, `${dimension.label} score reasons`)}
                  >
                    {visibleLoadingDimension === dimension.reasonKey && (
                      <p className="jd-score-panel__reason-muted">{text('正在加载评分原因与证据原文…', 'Loading score reasons and source evidence…')}</p>
                    )}
                    {visibleLoadingDimension !== dimension.reasonKey && detail && (
                      <>
                        <p className="jd-score-panel__reason-summary">{detail.summary}</p>
                        <div className="jd-score-panel__subscores" aria-label={text(`${dimension.label}子项评分`, `${dimension.label} subscores`)}>
                          {detail.subscores.map((subscore) => (
                            <div key={subscore.key}>
                              <span>{subscore.label}</span>
                              <strong>{formatJdScore(subscore.score, english)}</strong>
                              <small>{subscore.weight}%</small>
                            </div>
                          ))}
                        </div>
                        {detail.key === 'content_independence' && (
                          <JdContentRelations detail={detail} />
                        )}
                        {detail.findings.length === 0 ? (
                          <p className="jd-score-panel__reason-muted">{text('该维度没有需要单独说明的问题项。', 'This dimension has no issues that require separate explanation.')}</p>
                        ) : (
                          <div className="jd-score-panel__findings">
                            {detail.findings.map((finding) => (
                              <article key={finding.finding_id}>
                                <div className="jd-score-panel__finding-heading">
                                  <strong>{(english ? jdReasonSeverityLabelsEn : jdReasonSeverityLabels)[finding.severity]}</strong>
                                  <span>{(english ? jdReasonSourceLabelsEn : jdReasonSourceLabels)[finding.source]}</span>
                                </div>
                                <p>{finding.detail}</p>
                                {finding.remediation && (
                                  <small>{text('建议：', 'Recommendation: ')}{finding.remediation}</small>
                                )}
                                {finding.evidence.length > 0 ? (
                                  <div className="jd-score-panel__finding-evidence">
                                    <span>{text('证据原文', 'Source evidence')}</span>
                                    {finding.evidence.map((evidence, index) => (
                                      <blockquote key={`${finding.finding_id}-${index}`}>
                                        {evidence.text}
                                      </blockquote>
                                    ))}
                                  </div>
                                ) : finding.evidence_available ? (
                                  <small className="jd-score-panel__reason-muted">{text('该原因有证据引用，但暂未返回可展示原文。', 'This reason cites evidence, but no displayable source text was returned.')}</small>
                                ) : null}
                              </article>
                            ))}
                          </div>
                        )}
                        {detail.has_more && (
                          <p className="jd-score-panel__reason-muted">{text('还有更多原因项，可继续展开查看。', 'More reason items are available.')}</p>
                        )}
                      </>
                    )}
                    {visibleLoadingDimension !== dimension.reasonKey && !detail && (
                      <p className="jd-score-panel__reason-muted">
                        {reasonError ?? text('当前没有可展示的评分原因。', 'No displayable score reasons are available.')}
                      </p>
                    )}
                  </div>
                )}
            </div>
            )
          })}
        </div>
        {reasonError && !visibleExpandedDimension && (
          <p className="jd-score-panel__reason-muted">{text('评分原因暂时无法读取。', 'Score reasons are temporarily unavailable.')}</p>
        )}
      </div>
    </section>
  )
}

function GeneratedJobScorePanel({ job }: { job: JobDetail }) {
  const { english, text } = useUiLanguage()
  const quality: GeneratedJobQualityScores | null = job.generated_quality
  const basis = quality?.generation_basis
  const direction = basis?.direction ?? readLegacyGeneratedDirection(job.change_reason)
  const metrics = quality?.metrics
  const dimensions = quality ? [
    { label: text('综合评分', 'Overall score'), value: quality.overall_score },
    { label: text('内容完整度', 'Content completeness'), value: quality.content_detail_score },
    { label: text('技能结构', 'Skill structure'), value: quality.skill_profile_score },
    { label: text('方向匹配', 'Direction alignment'), value: quality.direction_alignment_score },
  ] : []
  const allSkills = [...job.required_skills, ...job.preferred_skills]
  const responsibilityCount = metrics?.responsibility_count ?? job.core_responsibilities.length
  const scenarioCount = metrics?.scenario_count ?? job.application_scenarios.length
  const requiredSkillCount = metrics?.required_skill_count ?? job.required_skills.length
  const preferredSkillCount = metrics?.preferred_skill_count ?? job.preferred_skills.length
  const skillCategoryCount = metrics?.skill_category_count
    ?? new Set(allSkills.map((skill) => skill.category)).size

  return (
    <div className="generated-quality-view">
      <section className="generated-quality-summary" aria-labelledby="generated-quality-score-heading">
        <div className="generated-quality-summary__heading">
          <div>
            <span className="generated-quality-badge">
              <Sparkles size={15} aria-hidden="true" />
              {text('AI 生成', 'AI generated')}
            </span>
            <h2 id="generated-quality-score-heading">{text('评分结果', 'Score result')}</h2>
          </div>
          <p>{quality
            ? text('从内容、技能和目标方向三个方面检查岗位是否完整清晰。', 'Check whether the job is complete and clear across content, skills, and target direction.')
            : text('该岗位尚未生成质量评分，下方仍可查看生成依据。', 'No quality score has been generated; the generation basis remains available below.')}</p>
        </div>
        {quality ? (
          <div className="generated-quality-scores" role="list" aria-label={text('生成岗位评分', 'Generated job scores')}>
            {dimensions.map((dimension) => (
              <div className="generated-quality-score-item" key={dimension.label} role="listitem">
                <span>{dimension.label}</span>
                <strong>{formatJdScore(dimension.value, english)}</strong>
                <div
                  className="generated-quality-score-meter"
                  role="progressbar"
                  aria-label={`${dimension.label} ${formatJdScore(dimension.value, english)}`}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={dimension.value}
                >
                  <span style={{ inlineSize: `${Math.min(100, Math.max(0, dimension.value))}%` }} />
                </div>
              </div>
            ))}
          </div>
        ) : (
          <p className="generated-quality-summary__empty">{text('尚未评分', 'Not scored')}</p>
        )}
      </section>

      <section className="generated-quality-reasons" aria-labelledby="generated-quality-reasons-heading">
        <div className="evidence-quality-section-heading">
          <div>
            <h2 id="generated-quality-reasons-heading">{text('为什么这样生成', 'Why it was generated this way')}</h2>
          </div>
        </div>
        <dl className="generated-quality-reason-list">
          {direction && (
            <div>
              <dt>{text('目标方向', 'Target direction')}</dt>
              <dd>{direction}</dd>
            </div>
          )}
          {basis?.summary && (
            <div>
              <dt>{text('生成说明', 'Generation notes')}</dt>
              <dd>{basis.summary}</dd>
            </div>
          )}
          <div>
            <dt>{text('岗位结构', 'Job structure')}</dt>
            <dd>
              {text(`由 ${responsibilityCount} 项核心职责和 ${scenarioCount} 个应用场景组成，明确岗位的工作范围。`, `Built from ${responsibilityCount} core responsibilities and ${scenarioCount} application scenarios to define the role scope.`)}
            </dd>
          </div>
          <div>
            <dt>{text('技能配置', 'Skill configuration')}</dt>
            <dd>
              {text(`包含 ${requiredSkillCount} 项必备技能、${preferredSkillCount} 项加分技能，覆盖 ${skillCategoryCount} 类能力。`, `Includes ${requiredSkillCount} required skills and ${preferredSkillCount} preferred skills across ${skillCategoryCount} capability categories.`)}
            </dd>
          </div>
          {metrics && (
            <div>
              <dt>{text('方向匹配', 'Direction alignment')}</dt>
              <dd>
                {text(`岗位内容覆盖目标方向的 ${Math.round(metrics.direction_term_coverage * 100)}%，方向相关技能占 ${Math.round(metrics.direction_aligned_skill_ratio * 100)}%。`, `Job content covers ${Math.round(metrics.direction_term_coverage * 100)}% of target-direction terms; aligned skills account for ${Math.round(metrics.direction_aligned_skill_ratio * 100)}%.`)}
              </dd>
            </div>
          )}
          {basis && basis.reference_job_names.length > 0 && (
            <div>
              <dt>{text('参考岗位', 'Reference jobs')}</dt>
              <dd>{basis.reference_job_names.join(english ? ', ' : '、')}</dd>
            </div>
          )}
        </dl>
      </section>

      {basis && basis.skill_rationales.length > 0 && (
        <section className="generated-quality-skills" aria-labelledby="generated-quality-skills-heading">
          <div className="evidence-quality-section-heading">
            <div>
              <h2 id="generated-quality-skills-heading">{text('技能选择', 'Skill selection')}</h2>
            </div>
            <span>{text(`${basis.skill_rationales.length} 项`, `${basis.skill_rationales.length} items`)}</span>
          </div>
          <div className="generated-quality-skill-list" role="list">
            {basis.skill_rationales.map((skill) => (
              <article className="generated-quality-skill" key={`${skill.name}-${skill.requirement_type}`} role="listitem">
                <div className="generated-quality-skill__name">
                  <strong>{skill.name}</strong>
                  <span>{skill.requirement_type === 'required' ? text('必备', 'Required') : text('加分', 'Preferred')}</span>
                </div>
                <p>{skill.reason}</p>
              </article>
            ))}
          </div>
        </section>
      )}
    </div>
  )
}

function readLegacyGeneratedDirection(changeReason: string | null): string | null {
  const prefix = '自然语言岗位生成直接发布 ['
  if (!changeReason?.startsWith(prefix)) return null
  const separatorIndex = changeReason.indexOf(']:')
  if (separatorIndex < 0) return null
  return changeReason.slice(separatorIndex + 2).trim() || null
}

export function EvidenceQualityPage({
  jobId,
  onBack,
}: EvidenceQualityPageProps) {
  const { english, text } = useUiLanguage()
  const [requestVersion, setRequestVersion] = useState(0)
  const currentRequestKey = `${jobId}:${requestVersion}`
  const [state, setState] = useState<PageState>(() => ({
    status: 'loading',
    requestKey: currentRequestKey,
  }))
  const requestSequenceRef = useRef(0)

  useEffect(() => {
    const controller = new AbortController()
    const requestSequence = requestSequenceRef.current + 1
    requestSequenceRef.current = requestSequence
    const requestKey = `${jobId}:${requestVersion}`

    void (async () => {
      const job = await getJob(jobId, controller.signal)
      if (
        controller.signal.aborted
        || requestSequenceRef.current !== requestSequence
      ) return

      if (
        job.generated_quality
        || readLegacyGeneratedDirection(job.change_reason)
      ) {
        setState({ status: 'generated', requestKey, data: job })
        return
      }

      const data = await getJobEvidenceQuality(jobId, controller.signal)
      if (
        !controller.signal.aborted
        && requestSequenceRef.current === requestSequence
      ) {
        setState({ status: 'success', requestKey, data })
      }
    })()
      .catch((error: unknown) => {
        if (
          !controller.signal.aborted
          && requestSequenceRef.current === requestSequence
        ) {
          setState({
            status: 'error',
            requestKey,
            error: presentEvidenceQualityError(error, english),
          })
        }
      })

    return () => controller.abort()
  }, [english, jobId, requestVersion])

  const visibleState: PageState = state.requestKey === currentRequestKey
    ? state
    : { status: 'loading', requestKey: currentRequestKey }
  const report = visibleState.status === 'success' ? visibleState.data : null
  const generatedJob = visibleState.status === 'generated' ? visibleState.data : null
  const isFallbackReport = report?.report_mode === 'job_detail_fallback'
  const dimensions = report ? presentEvidenceDimensions(report, english) : []
  const evidenceExcerpts = report
    ? [...new Map(report.evidence_excerpts.map((excerpt) => [excerpt.evidence_id, excerpt])).values()]
    : []
  const evidenceBySegment = new Map(
    evidenceExcerpts.map((excerpt) => [excerpt.segment_id, excerpt]),
  )
  const fallbackClaimEvidence = report && isFallbackReport
    ? report.claim_support.map((claim) => ({
      claim,
      excerpts: [...new Map(
        claim.valid_segment_ids
          .map((segmentId) => evidenceBySegment.get(segmentId))
          .filter((excerpt) => excerpt !== undefined)
          .map((excerpt) => [excerpt.evidence_id, excerpt]),
      ).values()],
    }))
    : []

  return (
    <section
      className="resource-page evidence-quality-page"
      aria-labelledby="evidence-quality-heading"
    >
      <ResourcePageHeader
        icon={ShieldCheck}
        headingId="evidence-quality-heading"
        eyebrow={text('JD 评分', 'Job description scoring')}
        title={report || generatedJob
          ? text(`${report?.job_name ?? generatedJob?.job_name}的 JD 评分`, `${report?.job_name ?? generatedJob?.job_name} JD score`)
          : text('岗位 JD 评分', 'Job description score')}
        actions={(
          <button className="rw-button evidence-quality-back" type="button" onClick={onBack}>
            <ArrowLeft size={17} aria-hidden="true" />
            {text('返回岗位详情', 'Back to job details')}
          </button>
        )}
      />

      {visibleState.status === 'loading' && (
        <ResourceFeedback tone="loading" title={text('正在读取 JD 评分与证据对照', 'Loading JD scores and evidence')}>
          {text('正在读取岗位评分和证据原文。', 'Loading job scores and source excerpts.')}
        </ResourceFeedback>
      )}

      {visibleState.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title={visibleState.error.title}
          action={visibleState.error.retryable ? (
            <button
              className="rw-button"
              type="button"
              onClick={() => setRequestVersion((version) => version + 1)}
            >
              <RefreshCw size={16} aria-hidden="true" />
              {text('重新加载', 'Reload')}
            </button>
          ) : undefined}
        >
          <p>{visibleState.error.message}</p>
          {!visibleState.error.retryable && (
            <button className="rw-button rw-button--quiet" type="button" onClick={onBack}>
              {text('关闭并返回岗位详情', 'Close and return to job details')}
            </button>
          )}
        </ResourceFeedback>
      )}

      {report && (
        <>
          <JdScorePanel
            jobId={jobId}
            report={report}
            scores={report.jd_quality}
            compact={isFallbackReport}
          />

          {isFallbackReport ? (
            <section className="evidence-quality-section" aria-labelledby="evidence-originals-heading">
              <div className="evidence-quality-section-heading">
                <div>
                  <h2 id="evidence-originals-heading">{text('证据原文', 'Source excerpts')}</h2>
                </div>
                <span>{evidenceExcerpts.length} {text('个片段', 'excerpts')}</span>
              </div>
              {fallbackClaimEvidence.length === 0 ? (
                <ResourceEmpty
                  headingLevel={3}
                  title={text('暂无证据原文', 'No source excerpts')}
                  description={text('当前岗位没有返回可展示的证据原文。', 'This job returned no source excerpts that can be displayed.')}
                />
              ) : (
                <div className="evidence-quality-claim-pairs" aria-label={text('事实与证据对应关系', 'Claim-to-evidence mapping')}>
                  {fallbackClaimEvidence.map(({ claim, excerpts }) => (
                    <article className="evidence-quality-claim-pair" key={claim.claim_id}>
                      <div className="evidence-quality-claim-pair__claim">
                        <span>{(english ? claimTypeLabelsEn : claimTypeLabels)[claim.claim_type]}</span>
                        {claim.requirement_type && (
                          <small>{formatRequirementType(claim.requirement_type, english)}</small>
                        )}
                        <strong>
                          {claim.claim_type === 'field'
                            ? formatEvidenceField(claim.text, english)
                            : claim.claim_type === 'level'
                              ? formatEvidenceLevel(claim.text, english)
                              : claim.text || text('未提供文本', 'No text provided')}
                        </strong>
                      </div>
                      <div className="evidence-quality-claim-pair__evidence">
                        {excerpts.length === 0 ? (
                          <span className="evidence-quality-claim-pair__empty">{text('暂无对应证据原文', 'No matching source excerpt')}</span>
                        ) : (
                          excerpts.map((excerpt) => (
                            <blockquote key={excerpt.evidence_id}>
                              {excerpt.source_text || excerpt.text_span}
                            </blockquote>
                          ))
                        )}
                      </div>
                    </article>
                  ))}
                </div>
              )}
            </section>
          ) : (
            <>
          <div className="evidence-quality-comparison-intro">
            <h2>{text('证据对照', 'Evidence review')}</h2>
          </div>

          <div className="evidence-quality-workspace">
            <section className="evidence-quality-overview" aria-labelledby="quality-overview-heading">
              <div className="evidence-quality-overview__summary">
                <div className="evidence-quality-section-heading">
                  <div>
                    <h2 id="quality-overview-heading">{text('证据对照结论', 'Evidence assessment')}</h2>
                    <p>{report.summary.headline}</p>
                    <p>{report.summary.source_statement}</p>
                  </div>
                  <AssessmentStatus status={report.status} />
                </div>
                <dl className="evidence-quality-scope">
                  <div>
                    <dt>{text('领域 / 层级', 'Field / level')}</dt>
                    <dd>{formatEvidenceField(report.scope.field, english) || text('未提供', 'Not provided')} / {formatEvidenceLevel(report.scope.level, english) || text('未提供', 'Not provided')}</dd>
                  </div>
                  <div>
                    <dt>{text('对照岗位（不含当前）', 'Peer jobs (excluding current)')}</dt>
                    <dd>{report.scope.peer_job_count} {text('个岗位', 'jobs')}</dd>
                  </div>
                  <div>
                    <dt>{text('评估文档', 'Documents assessed')}</dt>
                    <dd>{report.scope.evaluated_document_count} / {report.scope.document_count}</dd>
                  </div>
                  <div>
                    <dt>{text('评估来源 / 全部来源', 'Sources assessed / all sources')}</dt>
                    <dd>{report.scope.evaluated_source_count} / {report.scope.source_count}</dd>
                  </div>
                  <div>
                    <dt>{text('生成时间', 'Generated at')}</dt>
                    <dd>{formatEvidenceDateTime(report.generated_at, english)}</dd>
                  </div>
                  <div>
                    <dt>{text('评估覆盖', 'Assessment coverage')}</dt>
                    <dd>{getReportAssessmentCoverage(report, english)}</dd>
                  </div>
                </dl>
              </div>
              <div
                className="evidence-quality-score"
                aria-label={text(`证据策略分 ${formatEvidenceScore(report.overall_score)}`, `Evidence policy score ${formatEvidenceScore(report.overall_score, true)}`)}
              >
                <span>{text('证据策略分', 'Evidence policy score')}</span>
                <strong>{formatEvidenceScore(report.overall_score, english)}</strong>
                <p>{english ? 'Measures evidence coverage and policy execution; it is not a factual accuracy score.' : report.policy.score_interpretation}</p>
                <small>{text('该分数衡量证据覆盖与治理策略执行，不是事实正确率。', 'This score measures evidence coverage and policy execution, not factual accuracy.')}</small>
              </div>
            </section>

            <aside className="evidence-quality-boundary" aria-label={text('核验边界', 'Verification boundary')}>
                <FileCheck2 size={19} aria-hidden="true" />
                <div>
                  <strong>{text('尚未进行语义核验', 'Semantic verification not performed')}</strong>
                  <p>{text('引用完整不等于事实正确，仍需结合原文复核。', 'Complete citations do not prove factual accuracy. Review the source text.')}</p>
                </div>
            </aside>

            {dimensions.length > 0 && (
              <section className="evidence-quality-section" aria-labelledby="quality-dimensions-heading">
                <div className="evidence-quality-section-heading">
                  <div>
                    <h2 id="quality-dimensions-heading">{text('证据对照维度', 'Evidence dimensions')}</h2>
                  </div>
                </div>
                <div className="evidence-quality-dimensions" role="list">
                  {dimensions.map((dimension) => (
                    <article className="evidence-quality-dimension" key={dimension.key} role="listitem">
                      <div className="evidence-quality-dimension__name">
                        <h3>{dimension.label}</h3>
                        <AssessmentStatus status={dimension.status} />
                      </div>
                      <strong className="evidence-quality-dimension__score">
                        {dimension.keyValue}
                      </strong>
                      <p>{dimension.summary}</p>
                      <dl>
                        {dimension.metrics.map((metric) => (
                          <div key={metric.label}><dt>{metric.label}</dt><dd>{metric.value}</dd></div>
                        ))}
                      </dl>
                    </article>
                  ))}
                </div>
              </section>
            )}

          <section className="evidence-quality-section" aria-labelledby="claim-support-heading">
            <div className="evidence-quality-section-heading">
              <div>
                <h2 id="claim-support-heading">{text('原子事实支持清单', 'Atomic claim support')}</h2>
                <p>{text('覆盖标题、领域、层级、定义、职责、技能和场景。引用完整性不代表已完成事实核验。', 'Covers title, field, level, definition, responsibilities, skills, and scenarios. Citation completeness does not mean the claims have been verified.')}</p>
              </div>
              <span>{report.claim_support.length} {text('条', 'claims')} · {evidenceExcerpts.length} {text('个片段', 'excerpts')}</span>
            </div>
            {evidenceExcerpts.length > 0 && (
              <div className="evidence-quality-originals" aria-label={text('证据原文', 'Source excerpts')}>
                <div className="evidence-quality-originals__heading">
                  <strong>{text('证据原文', 'Source excerpts')}</strong>
                  <span>{evidenceExcerpts.length} {text('个片段', 'excerpts')}</span>
                </div>
                <ul>
                  {evidenceExcerpts.map((excerpt) => (
                    <li key={excerpt.evidence_id}>
                      <blockquote>{excerpt.source_text || excerpt.text_span}</blockquote>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {report.claim_support.length === 0 ? (
              <ResourceEmpty
                headingLevel={3}
                title={text('暂无可检查的原子事实', 'No atomic claims to inspect')}
                description={text('当前岗位版本没有返回原子事实支持记录，引用完整性尚不可评估。', 'This job version returned no atomic claim support records, so citation completeness cannot be assessed.')}
              />
            ) : (
              <div className="evidence-quality-table-wrap">
                <table className="evidence-quality-table evidence-quality-table--claims">
                  <thead>
                    <tr>
                      <th scope="col">{text('原子事实', 'Atomic claim')}</th>
                      <th scope="col">{text('引用完整性', 'Citation completeness')}</th>
                      <th scope="col">{text('引用计数', 'Citation count')}</th>
                      <th scope="col">{text('独立支持', 'Independent support')}</th>
                      <th scope="col">{text('技能要求', 'Skill requirement')}</th>
                      <th scope="col">{text('语义核验', 'Semantic verification')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.claim_support.map((claim) => {
                      const excerpts = report.evidence_excerpts.filter((excerpt) =>
                        claim.valid_segment_ids.includes(excerpt.segment_id),
                      )
                      return (
                        <Fragment key={claim.claim_id}>
                          <tr>
                            <th scope="row" data-label={text('原子事实', 'Atomic claim')}>
                              <strong>{(english ? claimTypeLabelsEn : claimTypeLabels)[claim.claim_type]}</strong>
                              <p>{claim.text || text('未提供文本', 'No text provided')}</p>
                            </th>
                            <td data-label={text('引用完整性', 'Citation completeness')}>
                              <strong>{(english ? citationStatusLabelsEn : citationStatusLabels)[claim.citation_status]}</strong>
                            </td>
                            <td data-label={text('引用计数', 'Citation count')}>
                              {claim.valid_evidence_count}/{claim.referenced_evidence_count} {text('条有效', 'valid')}
                            </td>
                            <td data-label={text('独立支持', 'Independent support')}>
                              {claim.claim_type === 'skill'
                                ? text(`${claim.independent_support_count} 个来源组`, `${claim.independent_support_count} source groups`)
                                : text('仅技能事实计算', 'Calculated for skill claims only')}
                            </td>
                            <td data-label={text('技能要求', 'Skill requirement')}>
                              {formatRequirementType(claim.requirement_type, english)}
                              {claim.claim_type === 'skill' && (
                                <small>
                                  {text('必需', 'Required')} {claim.required_support_count} / {text('优选', 'Preferred')} {claim.preferred_support_count}
                                  {claim.requirement_conflict ? text('，存在冲突', ', conflicting') : ''}
                                </small>
                              )}
                            </td>
                            <td data-label={text('语义核验', 'Semantic verification')}>{text('未核验', 'Not verified')}</td>
                          </tr>
                          <tr className="evidence-quality-table__detail-row">
                            <td colSpan={6}>
                              <details>
                                <summary>
                                  {text('查看证据原文', 'View source excerpts')} ({excerpts.length} {text('个有效片段', 'valid excerpts')})
                                </summary>
                                <div className="evidence-quality-claim-evidence">
                                  <div className="evidence-quality-excerpts">
                                    <strong>{text('引用原文', 'Cited text')}</strong>
                                    {excerpts.length === 0 ? (
                                      <p>{text('没有可回溯的有效证据片段。', 'No traceable valid evidence excerpts.')}</p>
                                    ) : (
                                      <ul>
                                        {excerpts.map((excerpt) => (
                                          <li key={excerpt.evidence_id}>
                                            <blockquote>{excerpt.source_text || excerpt.text_span}</blockquote>
                                          </li>
                                        ))}
                                      </ul>
                                    )}
                                  </div>
                                </div>
                              </details>
                            </td>
                          </tr>
                        </Fragment>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="evidence-quality-section" aria-labelledby="source-ledger-heading">
            <div className="evidence-quality-section-heading">
              <div>
                <h2 id="source-ledger-heading">{text('来源台账', 'Source ledger')}</h2>
              </div>
              <span>{report.sources.length} {text('份原始文档', 'source documents')}</span>
            </div>
            {report.sources.length === 0 ? (
              <ResourceEmpty
                headingLevel={3}
                title={text('没有可展示的来源', 'No sources to display')}
                description={text('当前成果没有返回来源台账，因此交叉佐证与时效不能判定为通过。', 'No source ledger was returned, so corroboration and freshness cannot be marked as passed.')}
              />
            ) : (
              <div className="evidence-quality-table-wrap">
                <table className="evidence-quality-table evidence-quality-table--sources">
                  <thead>
                    <tr>
                      <th scope="col">{text('来源', 'Source')}</th>
                      <th scope="col">{text('类型与配置等级', 'Type and configured trust')}</th>
                      <th scope="col">{text('发布时间', 'Published at')}</th>
                      <th scope="col">{text('时效', 'Freshness')}</th>
                      <th scope="col">{text('重复判定', 'Duplicate assessment')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.sources.map((source) => {
                      const safeSourceUrl = getSafeSourceUrl(source.source_url)
                      return (
                        <tr key={source.raw_posting_id}>
                          <th scope="row" data-label={text('来源', 'Source')}>
                            {safeSourceUrl ? (
                              <a href={safeSourceUrl} target="_blank" rel="noopener noreferrer">{source.source_name}</a>
                            ) : <strong>{source.source_name}</strong>}
                            {source.company && <span>{source.company}</span>}
                          </th>
                          <td data-label={text('类型与配置等级', 'Type and configured trust')}>
                            <span>{formatEvidenceSourceType(source.source_type, english)}</span>
                            <strong>{formatTrustLevel(source.trust_level, english)}</strong>
                          </td>
                          <td data-label={text('发布时间', 'Published at')}>
                            {formatEvidenceDateTime(source.published_at, english)}
                            <small>{text('采集：', 'Collected: ')}{formatEvidenceDateTime(source.collected_at, english)}</small>
                          </td>
                          <td data-label={text('时效', 'Freshness')}>{(english ? freshnessLabelsEn : freshnessLabels)[source.freshness]}</td>
                          <td data-label={text('重复判定', 'Duplicate assessment')}>
                            {(english ? duplicateClassificationLabelsEn : duplicateClassificationLabels)[source.duplicate_classification]}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="evidence-quality-section" aria-labelledby="quality-findings-heading">
            <div className="evidence-quality-section-heading">
              <div>
                <h2 id="quality-findings-heading">{text('问题与行动建议', 'Findings and actions')}</h2>
              </div>
              <span>{report.findings.length} {text('项', 'items')}</span>
            </div>
            {report.findings.length === 0 ? (
              <ResourceEmpty
                headingLevel={3}
                title={text('没有返回问题项', 'No findings returned')}
                description={text('没有问题项不等于事实已核验，请继续遵循本成果的策略边界。', 'No findings does not mean the facts were verified. Continue to follow the report policy boundary.')}
              />
            ) : (
              <ol className="evidence-quality-findings">
                {report.findings.map((finding, index) => (
                  <li key={`${finding.code}-${index}`} className={`evidence-quality-finding evidence-quality-finding--${finding.severity}`}>
                    <div>
                      <span>{(english ? findingSeverityLabelsEn : findingSeverityLabels)[finding.severity]}</span>
                      <h3>{finding.title}</h3>
                      <p>{finding.detail}</p>
                    </div>
                    <dl>
                      <div><dt>{text('检查维度', 'Dimension')}</dt><dd>{getFindingDimensionLabel(finding, english)}</dd></div>
                      <div><dt>{text('关联对象', 'Related objects')}</dt><dd>{finding.claim_ids.length} {text('条事实', 'claims')} / {finding.raw_posting_ids.length} {text('文档', 'documents')}</dd></div>
                      <div><dt>{text('建议', 'Guidance')}</dt><dd>{getFindingGuidance(finding, english)}</dd></div>
                    </dl>
                  </li>
                ))}
              </ol>
            )}
          </section>

          </div>
            </>
          )}
        </>
      )}

      {generatedJob && <GeneratedJobScorePanel job={generatedJob} />}
    </section>
  )
}
