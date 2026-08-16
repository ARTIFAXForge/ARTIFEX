import { Fragment, useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  BadgeCheck,
  CircleAlert,
  CircleHelp,
  FileCheck2,
  RefreshCw,
  ShieldCheck,
  TriangleAlert,
} from 'lucide-react'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
} from '../../components/workspace/ResourceWorkspace'
import { getJobEvidenceQuality } from './api'
import {
  citationStatusLabels,
  claimTypeLabels,
  duplicateClassificationLabels,
  evidenceStatusLabels,
  evidenceStatusTones,
  findingSeverityLabels,
  formatEvidenceDateTime,
  formatEvidenceRatio,
  formatEvidenceScore,
  formatRequirementType,
  formatTrustLevel,
  freshnessLabels,
  getFindingDimensionLabel,
  getFindingGuidance,
  getReportAssessmentCoverage,
  getSafeSourceUrl,
  presentEvidenceDimensions,
  presentEvidenceQualityError,
  type EvidenceQualityErrorPresentation,
} from './presentation'
import type {
  EvidenceAssessmentStatus,
  EvidenceQualityReport,
} from './types'
import './EvidenceQualityPage.css'

type EvidenceQualityPageProps = {
  jobId: string
  onBack: () => void
}

type PageState =
  | { status: 'loading'; requestKey: string }
  | { status: 'success'; requestKey: string; data: EvidenceQualityReport }
  | { status: 'error'; requestKey: string; error: EvidenceQualityErrorPresentation }

function StatusIcon({ status }: { status: EvidenceAssessmentStatus }) {
  if (status === 'reliable') return <BadgeCheck size={18} aria-hidden="true" />
  if (status === 'review_required') return <TriangleAlert size={18} aria-hidden="true" />
  if (status === 'insufficient_evidence') return <CircleAlert size={18} aria-hidden="true" />
  return <CircleHelp size={18} aria-hidden="true" />
}

function AssessmentStatus({ status }: { status: EvidenceAssessmentStatus }) {
  return (
    <span className={`evidence-quality-status evidence-quality-status--${evidenceStatusTones[status]}`}>
      <StatusIcon status={status} />
      {evidenceStatusLabels[status]}
    </span>
  )
}

export function EvidenceQualityPage({
  jobId,
  onBack,
}: EvidenceQualityPageProps) {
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

    void getJobEvidenceQuality(jobId, controller.signal)
      .then((data) => {
        if (
          !controller.signal.aborted
          && requestSequenceRef.current === requestSequence
        ) {
          setState({ status: 'success', requestKey, data })
        }
      })
      .catch((error: unknown) => {
        if (
          !controller.signal.aborted
          && requestSequenceRef.current === requestSequence
        ) {
          setState({
            status: 'error',
            requestKey,
            error: presentEvidenceQualityError(error),
          })
        }
      })

    return () => controller.abort()
  }, [jobId, requestVersion])

  const visibleState: PageState = state.requestKey === currentRequestKey
    ? state
    : { status: 'loading', requestKey: currentRequestKey }
  const report = visibleState.status === 'success' ? visibleState.data : null
  const dimensions = report ? presentEvidenceDimensions(report) : []

  return (
    <section
      className="resource-page evidence-quality-page"
      aria-labelledby="evidence-quality-heading"
    >
      <ResourcePageHeader
        icon={ShieldCheck}
        headingId="evidence-quality-heading"
        eyebrow="Evidence quality"
        title={report ? `${report.job_name}的证据质量` : '岗位证据质量'}
        description="汇总证据治理策略的检查结果，保留未评估项，不把引用完整度当作事实正确率。"
        actions={(
          <button className="rw-button evidence-quality-back" type="button" onClick={onBack}>
            <ArrowLeft size={17} aria-hidden="true" />
            返回岗位详情
          </button>
        )}
        context={report ? <code>{report.job_version_id}</code> : <code>{jobId}</code>}
      />

      {visibleState.status === 'loading' && (
        <ResourceFeedback tone="loading" title="正在读取证据质量成果">
          正在核对岗位版本、原子事实、来源台账与策略检查结果。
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
              重新加载
            </button>
          ) : undefined}
        >
          <p>{visibleState.error.message}</p>
          {!visibleState.error.retryable && (
            <button className="rw-button rw-button--quiet" type="button" onClick={onBack}>
              关闭并返回岗位详情
            </button>
          )}
        </ResourceFeedback>
      )}

      {report && (
        <div className="evidence-quality-workspace">
          {report.report_mode === 'job_detail_fallback' && (
            <aside className="evidence-quality-boundary" aria-label="当前数据边界">
              <CircleAlert size={19} aria-hidden="true" />
              <div>
                <strong>当前为岗位详情降级视图</strong>
                <p>后端未提供证据质量审计接口。本页只核对岗位详情中可见的 evidence_id，不计算多源、噪声、时效、近重复或事实正确性。</p>
              </div>
            </aside>
          )}
          <section className="evidence-quality-overview" aria-labelledby="quality-overview-heading">
            <div className="evidence-quality-overview__summary">
              <div className="evidence-quality-section-heading">
                <div>
                  <h2 id="quality-overview-heading">当前结论</h2>
                  <p>{report.summary.headline}</p>
                  <p>{report.summary.source_statement}</p>
                </div>
                <AssessmentStatus status={report.status} />
              </div>
              <dl className="evidence-quality-scope">
                <div>
                  <dt>规范岗位</dt>
                  <dd>{report.scope.normalized_name || '未提供'}</dd>
                </div>
                <div>
                  <dt>领域 / 层级</dt>
                  <dd>{report.scope.field || '未提供'} / {report.scope.level || '未提供'}</dd>
                </div>
                <div>
                  <dt>对照岗位（不含当前）</dt>
                  <dd>{report.scope.peer_job_count} 个岗位</dd>
                </div>
                <div>
                  <dt>评估文档</dt>
                  <dd>{report.scope.evaluated_document_count} / {report.scope.document_count} 份</dd>
                </div>
                <div>
                  <dt>评估来源 / 全部来源</dt>
                  <dd>{report.scope.evaluated_source_count} / {report.scope.source_count} 个</dd>
                </div>
                <div>
                  <dt>生成时间</dt>
                  <dd>{formatEvidenceDateTime(report.generated_at)}</dd>
                </div>
                <div>
                  <dt>评估覆盖</dt>
                  <dd>{getReportAssessmentCoverage(report)}</dd>
                </div>
              </dl>
            </div>
            <div className="evidence-quality-score" aria-label={`策略质量分 ${formatEvidenceScore(report.overall_score)}`}>
              <span>策略质量分</span>
              <strong>{formatEvidenceScore(report.overall_score)}</strong>
              <p>{report.policy.score_interpretation}</p>
              <small>该分数衡量证据覆盖与治理策略执行，不是事实正确率。</small>
            </div>
          </section>

          <aside className="evidence-quality-boundary" aria-label="核验边界">
            <FileCheck2 size={19} aria-hidden="true" />
            <div>
              <strong><code>semantic_verification={report.dimensions.grounding.semantic_verification}</code></strong>
              <p>{report.summary.grounding_statement}</p>
              <p>当前成果未进行语义事实核验。引用完整≠事实正确，引用存在也不代表其足以支持原子事实。</p>
            </div>
          </aside>

          <section className="evidence-quality-section" aria-labelledby="quality-dimensions-heading">
            <div className="evidence-quality-section-heading">
              <div>
                <h2 id="quality-dimensions-heading">五维策略检查</h2>
                <p>分别呈现交叉佐证、清洗、时效、近重复风险与引用完整性，不把未评估项折算为通过。</p>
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

          <section className="evidence-quality-section" aria-labelledby="claim-support-heading">
            <div className="evidence-quality-section-heading">
              <div>
                <h2 id="claim-support-heading">原子事实（claim）支持清单</h2>
                <p>覆盖标题、领域、层级、定义、职责、技能和场景。引用完整性不代表已完成事实核验。</p>
              </div>
              <span>{report.claim_support.length} 条 · {report.evidence_excerpts.length} 个片段</span>
            </div>
            {report.claim_support.length === 0 ? (
              <ResourceEmpty
                headingLevel={3}
                title="暂无可检查的原子事实"
                description="当前岗位版本没有返回原子事实支持记录，引用完整性尚不可评估。"
              />
            ) : (
              <div className="evidence-quality-table-wrap">
                <table className="evidence-quality-table evidence-quality-table--claims">
                  <thead>
                    <tr>
                      <th scope="col">原子事实</th>
                      <th scope="col">引用完整性</th>
                      <th scope="col">引用计数</th>
                      <th scope="col">独立支持</th>
                      <th scope="col">技能要求</th>
                      <th scope="col">语义核验</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.claim_support.map((claim) => {
                      const excerpts = report.evidence_excerpts.filter((excerpt) =>
                        claim.valid_segment_ids.includes(excerpt.segment_id),
                      )
                      const unavailableSegmentIds = claim.referenced_segment_ids.filter(
                        (segmentId) => !claim.valid_segment_ids.includes(segmentId),
                      )
                      return (
                        <Fragment key={claim.claim_id}>
                          <tr>
                            <th scope="row" data-label="原子事实">
                              <strong>{claimTypeLabels[claim.claim_type]}</strong>
                              <p>{claim.text || '未提供文本'}</p>
                              <code>{claim.claim_id}</code>
                            </th>
                            <td data-label="引用完整性">
                              <strong>{citationStatusLabels[claim.citation_status]}</strong>
                            </td>
                            <td data-label="引用计数">
                              {claim.valid_evidence_count}/{claim.referenced_evidence_count} 条有效
                            </td>
                            <td data-label="独立支持">
                              {claim.claim_type === 'skill'
                                ? `${claim.independent_support_count} 个来源组`
                                : '仅技能事实计算'}
                            </td>
                            <td data-label="技能要求">
                              {formatRequirementType(claim.requirement_type)}
                              {claim.claim_type === 'skill' && (
                                <small>
                                  必需 {claim.required_support_count} / 优选 {claim.preferred_support_count}
                                  {claim.requirement_conflict ? '，存在冲突' : ''}
                                </small>
                              )}
                            </td>
                            <td data-label="语义核验"><code>{report.dimensions.grounding.semantic_verification}</code></td>
                          </tr>
                          <tr className="evidence-quality-table__detail-row">
                            <td colSpan={6}>
                              <details>
                                <summary>
                                  核对证据片段与来源组（{excerpts.length} 个有效片段）
                                </summary>
                                <div className="evidence-quality-claim-evidence">
                                  <div>
                                    <strong>片段 ID</strong>
                                    <p>引用：{claim.referenced_segment_ids.join('、') || '无'}</p>
                                    <p>有效：{claim.valid_segment_ids.join('、') || '无'}</p>
                                    {unavailableSegmentIds.length > 0 && (
                                      <p>未找到：{unavailableSegmentIds.join('、')}</p>
                                    )}
                                  </div>
                                  <div>
                                    <strong>跨源支持</strong>
                                    {claim.claim_type === 'skill' ? (
                                      <>
                                        <p>全部：{claim.supporting_source_groups.join('、') || '无'}</p>
                                        <p>必需：{claim.required_source_groups.join('、') || '无'}</p>
                                        <p>优选：{claim.preferred_source_groups.join('、') || '无'}</p>
                                      </>
                                    ) : <p>非技能事实不计算跨源支持。</p>}
                                  </div>
                                  <div className="evidence-quality-excerpts">
                                    <strong>引用原文</strong>
                                    {excerpts.length === 0 ? (
                                      <p>没有可回溯的有效证据片段。</p>
                                    ) : (
                                      <ul>
                                        {excerpts.map((excerpt) => (
                                          <li key={excerpt.evidence_id}>
                                            <blockquote>{excerpt.text_span}</blockquote>
                                            <code>{excerpt.evidence_id} · {excerpt.segment_id} · {excerpt.raw_posting_id}</code>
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
                <h2 id="source-ledger-heading">来源台账</h2>
                <p>这里列出本次成果实际返回的来源与时间。来源数量不是交叉验证结论。</p>
              </div>
              <span>{report.sources.length} 份原始文档</span>
            </div>
            {report.sources.length === 0 ? (
              <ResourceEmpty
                headingLevel={3}
                title="没有可展示的来源"
                description="当前成果没有返回来源台账，因此交叉佐证与时效不能判定为通过。"
              />
            ) : (
              <div className="evidence-quality-table-wrap">
                <table className="evidence-quality-table evidence-quality-table--sources">
                  <thead>
                    <tr>
                      <th scope="col">来源</th>
                      <th scope="col">类型与配置等级</th>
                      <th scope="col">发布时间</th>
                      <th scope="col">时效</th>
                      <th scope="col">重复判定</th>
                      <th scope="col">独立来源组</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.sources.map((source) => {
                      const safeSourceUrl = getSafeSourceUrl(source.source_url)
                      return (
                        <tr key={source.raw_posting_id}>
                          <th scope="row" data-label="来源">
                            {safeSourceUrl ? (
                              <a href={safeSourceUrl} target="_blank" rel="noopener noreferrer">{source.source_name}</a>
                            ) : <strong>{source.source_name}</strong>}
                            <code>{source.source_id} · {source.raw_posting_id}</code>
                            <span>{source.company || source.external_id || '无公司或外部编号'}</span>
                          </th>
                          <td data-label="类型与配置等级">
                            <span>{source.source_type}</span>
                            <strong>{formatTrustLevel(source.trust_level)}</strong>
                          </td>
                          <td data-label="发布时间">
                            {formatEvidenceDateTime(source.published_at)}
                            <small>采集：{formatEvidenceDateTime(source.collected_at)}</small>
                          </td>
                          <td data-label="时效">{freshnessLabels[source.freshness]}</td>
                          <td data-label="重复判定">
                            {duplicateClassificationLabels[source.duplicate_classification]}
                            {source.dedup_status && <small>{source.dedup_status}</small>}
                            <small>内容哈希：<code>{source.content_hash || '未提供'}</code></small>
                          </td>
                          <td data-label="独立来源组"><code>{source.independent_source_group}</code></td>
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
                <h2 id="quality-findings-heading">问题与行动建议</h2>
                <p>建议用于补证与人工复核，不会直接修改岗位、来源或审核状态。</p>
              </div>
              <span>{report.findings.length} 项</span>
            </div>
            {report.findings.length === 0 ? (
              <ResourceEmpty
                headingLevel={3}
                title="没有返回问题项"
                description="没有问题项不等于事实已核验，请继续遵循本成果的策略边界。"
              />
            ) : (
              <ol className="evidence-quality-findings">
                {report.findings.map((finding, index) => (
                  <li key={`${finding.code}-${index}`} className={`evidence-quality-finding evidence-quality-finding--${finding.severity}`}>
                    <div>
                      <span>{findingSeverityLabels[finding.severity]}</span>
                      <h3>{finding.title}</h3>
                      <p>{finding.detail}</p>
                    </div>
                    <dl>
                      <div><dt>检查维度</dt><dd>{getFindingDimensionLabel(finding)}</dd></div>
                      <div><dt>关联对象</dt><dd>{finding.claim_ids.length} 条事实 / {finding.raw_posting_ids.length} 文档</dd></div>
                      {finding.claim_ids.length > 0 && (
                        <div><dt>事实 ID</dt><dd><code>{finding.claim_ids.join('、')}</code></dd></div>
                      )}
                      {finding.raw_posting_ids.length > 0 && (
                        <div><dt>文档 ID</dt><dd><code>{finding.raw_posting_ids.join('、')}</code></dd></div>
                      )}
                      <div><dt>建议</dt><dd>{getFindingGuidance(finding)}</dd></div>
                    </dl>
                  </li>
                ))}
              </ol>
            )}
          </section>

          <section className="evidence-quality-policy" aria-labelledby="quality-policy-heading">
            <div>
              <h2 id="quality-policy-heading">策略说明</h2>
              {report.report_mode === 'job_detail_fallback' ? (
                <p><code>{report.policy.policy_version}</code> · 当前只展示岗位接口可见字段，没有执行证据质量评分策略。</p>
              ) : (
                <p><code>{report.policy.policy_version}</code> · 最多比较 {report.policy.max_documents} 份文档，近重复阈值 {formatEvidenceRatio(report.policy.near_duplicate_threshold)}</p>
              )}
            </div>
            {report.report_mode === 'job_detail_fallback' ? (
              <ul>
                <li>{report.policy.trust_level_interpretation}</li>
                <li>{report.policy.missing_cleaning_result_interpretation}</li>
                <li>{report.policy.duplication_interpretation}</li>
                <li>{report.policy.threshold_interpretation}</li>
              </ul>
            ) : (
              <ul>
                <li>新鲜阈值 {report.policy.freshness_fresh_days} 天，陈旧阈值 {report.policy.freshness_stale_days} 天。</li>
                <li>可靠状态至少需要 {report.policy.reliable_min_independent_sources} 个独立来源组。</li>
                <li>认可来源配置等级：{report.policy.reliable_trust_levels.join('、')}；{report.policy.trust_level_interpretation}</li>
                <li>{report.policy.missing_cleaning_result_interpretation}</li>
                <li>近重复使用 {report.policy.shingle_size} 字符的完整 shingle Jaccard；哈希桶只用于不会漏检的上界短路。</li>
                <li>每份文档最多使用 {report.policy.max_comparison_characters.toLocaleString('zh-CN')} 个规范化字符进行近重复比较；本次有 {report.policy.comparison_text_truncated_document_count} 份被截断。</li>
                <li>{report.policy.duplication_interpretation}</li>
                <li>{report.policy.noise_interpretation}</li>
                <li>{report.policy.threshold_interpretation}</li>
                <li>不计分清洗 warning：{report.policy.non_penalized_cleaning_warnings.join('、') || '无'}</li>
                <li>{report.policy.comparison_truncated ? '本次比较已按策略上限截断。' : '本次比较未触发文档上限截断。'}</li>
              </ul>
            )}
          </section>
        </div>
      )}
    </section>
  )
}
