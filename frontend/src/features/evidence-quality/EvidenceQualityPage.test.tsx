import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiRequestError } from '../../api/client.ts'
import {
  getJob,
  type GeneratedJobQualityScores,
  type JobDetail,
} from '../jobs/api.ts'
import { getJobEvidenceQuality, getJobQualityReasons } from './api.ts'
import { EvidenceQualityPage } from './EvidenceQualityPage.tsx'
import { evidenceQualityReportFixture } from '../../test/evidenceQualityReportFixture.ts'
import type { EvidenceQualityReport, JobQualityReasons } from './types.ts'

vi.mock('./api.ts', () => ({
  getJobEvidenceQuality: vi.fn(),
  getJobQualityReasons: vi.fn(),
}))
vi.mock('../jobs/api.ts', () => ({
  getJob: vi.fn(),
}))

const mockedGetJob = vi.mocked(getJob)
const mockedGetJobEvidenceQuality = vi.mocked(getJobEvidenceQuality)
const mockedGetJobQualityReasons = vi.mocked(getJobQualityReasons)

const jobDetailFixture: JobDetail = {
  job_id: evidenceQualityReportFixture.job_id,
  job_number: 'JOB-000001',
  job_version_id: evidenceQualityReportFixture.job_version_id,
  job_name: evidenceQualityReportFixture.job_name,
  normalized_name: 'ai_application_engineer',
  field: 'artificial_intelligence',
  field_name: '人工智能',
  level: 'junior',
  status: 'published',
  confidence: 0.9,
  note: null,
  published_at: '2026-07-09T08:00:00Z',
  version: 1,
  definition: '负责 AI 应用开发。',
  review_status: 'published',
  change_reason: null,
  core_responsibilities: ['设计并交付 AI 应用。'],
  application_scenarios: ['企业智能助手。'],
  sources: [],
  required_skills: [],
  preferred_skills: [],
  quality_scores: evidenceQualityReportFixture.jd_quality ?? null,
  generated_quality: null,
  created_at: '2026-07-09T08:00:00Z',
  updated_at: '2026-07-09T08:00:00Z',
}

const unavailableQualityReasons: JobQualityReasons = {
  available: false,
  evaluation_id: null,
  job_version_id: evidenceQualityReportFixture.job_version_id,
  rubric_version: null,
  score_as_of: null,
  score_status: 'not_assessed',
  dimensions: [],
  selected_dimension: null,
  detail: null,
}

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise
    reject = rejectPromise
  })
  return { promise, resolve, reject }
}

beforeEach(() => {
  vi.clearAllMocks()
  mockedGetJob.mockResolvedValue(jobDetailFixture)
  mockedGetJobEvidenceQuality.mockResolvedValue(evidenceQualityReportFixture)
  mockedGetJobQualityReasons.mockResolvedValue(unavailableQualityReasons)
})

describe('EvidenceQualityPage', () => {
  it('renders the JD score, verdict, comparison and actions without the source ledger', async () => {
    render(
      <EvidenceQualityPage
        jobId={evidenceQualityReportFixture.job_id}
        onBack={() => undefined}
      />,
    )

    expect(await screen.findByRole('heading', { name: 'AI 应用工程师的 JD 评分' })).toBeVisible()
    const scorePanel = screen.getByRole('heading', { name: 'JD 综合评分' }).closest('section')
    expect(scorePanel).not.toBeNull()
    expect(within(scorePanel as HTMLElement).getByText('人工智能')).toBeVisible()
    expect(within(scorePanel as HTMLElement).getByText('初级')).toBeVisible()
    expect(within(scorePanel as HTMLElement).getByText('已发布')).toBeVisible()
    expect(within(scorePanel as HTMLElement).getByText('领域')).toBeVisible()
    expect(within(scorePanel as HTMLElement).getByText('层级')).toBeVisible()
    expect(within(scorePanel as HTMLElement).getByText('状态')).toBeVisible()
    expect(within(scorePanel as HTMLElement).getByText('发布时间')).toBeVisible()
    expect(within(scorePanel as HTMLElement).getByText('更新时间')).toBeVisible()
    expect(within(scorePanel as HTMLElement).getAllByText(/2026年7月9日/)).toHaveLength(2)
    expect(screen.getByText('91 分')).toBeVisible()
    expect(screen.getByText('数据记录')).toBeVisible()
    expect(screen.getByText('内容独立性')).toBeVisible()
    expect(screen.getByRole('heading', { name: '证据对照' })).toBeVisible()
    const comparison = screen.getByRole('heading', { name: '证据对照' }).closest('section')
    expect(comparison).not.toBeNull()
    expect(within(comparison as HTMLElement).getByText('岗位标题')).toBeVisible()
    expect(within(comparison as HTMLElement).getByText('技能事实')).toBeVisible()
    expect(within(comparison as HTMLElement).getByText('熟悉 Python，有大模型应用开发经验。')).toBeVisible()

    // 评分器算出的结论、五个交叉验证维度与行动建议必须有出口（F038）。
    const verdict = screen.getByRole('heading', { name: '证据对照结论' }).closest('section')
    expect(verdict).not.toBeNull()
    expect(within(verdict as HTMLElement).getByText('现有证据包含需要人工复核的质量风险')).toBeVisible()
    expect(within(verdict as HTMLElement).getByText('分析 2 份原始招聘文档，折叠为 1 个独立来源组。')).toBeVisible()
    expect(within(verdict as HTMLElement).getAllByText('仅校验引用片段存在且非空；引用完整不代表语义蕴含或事实正确。').length).toBeGreaterThan(0)
    expect(within(verdict as HTMLElement).getByText('交叉佐证')).toBeVisible()
    expect(within(verdict as HTMLElement).getByText('引用完整性')).toBeVisible()
    const actions = screen.getByRole('heading', { name: '问题与行动建议' }).closest('section')
    expect(actions).not.toBeNull()
    expect(within(actions as HTMLElement).getByText('语义事实核验尚未评估')).toBeVisible()
    expect(within(actions as HTMLElement).getByText('人工复核原子事实与引用片段的语义支持关系。')).toBeVisible()

    // 来源台账与内部编号仍然不外露。
    expect(screen.queryByRole('heading', { name: '原子事实支持清单' })).toBeNull()
    expect(screen.queryByRole('heading', { name: '来源台账' })).toBeNull()
    expect(screen.queryByText('示例招聘网站')).toBeNull()
  })

  it('renders a concise generated-job score page with user-facing generation reasons', async () => {
    const generatedQuality: GeneratedJobQualityScores = {
      evaluation_id: 'gjqe_generated',
      rubric_version: 'generated_role_quality_v1.0',
      schema_version: '1.0.0',
      evaluator_version: 'generated-role-quality/1.0.1',
      score_scope: 'generated_role',
      score_status: 'scored',
      overall_score: 91.4,
      content_detail_score: 92,
      skill_profile_score: 90,
      direction_alignment_score: 92,
      scored_at: '2026-08-27T08:00:00Z',
      excluded_dimensions: ['temporal', 'extraction_evidence'],
      weights: {
        content_detail: 0.45,
        skill_profile: 0.35,
        direction_alignment: 0.2,
      },
      metrics: {
        definition_char_count: 240,
        responsibility_count: 5,
        responsibility_average_char_count: 48,
        scenario_count: 3,
        scenario_average_char_count: 42,
        skill_count: 8,
        required_skill_count: 6,
        preferred_skill_count: 2,
        skill_category_count: 3,
        direction_term_count: 4,
        covered_direction_term_count: 4,
        direction_term_coverage: 1,
        title_direction_aligned: true,
        direction_aligned_skill_ratio: 0.25,
      },
      findings: [],
      generation_basis: {
        direction: '生成面向企业 Agent 产品落地与工作流交付的岗位',
        summary: '结合真实参考岗位的智能体编排、接口交付与质量保障能力，形成职责边界清楚的岗位。',
        reference_job_names: ['智能体应用工程师', 'AI 产品工程师'],
        skill_rationales: [{
          name: '智能体工作流编排',
          requirement_type: 'required',
          reason: '用于设计可恢复的任务流程并明确工具调用边界。',
        }],
      },
      limitations: [
        '生成岗位是职业概念，不是招聘快照；招聘时效不适用且不参与评分。',
      ],
    }
    mockedGetJob.mockResolvedValue({
      ...jobDetailFixture,
      job_id: 'job_generated',
      job_name: '企业 Agent 产品交付工程师',
      generated_quality: generatedQuality,
    })

    render(<EvidenceQualityPage jobId="job_generated" onBack={() => undefined} />)

    expect(await screen.findByRole('heading', { name: '企业 Agent 产品交付工程师的 JD 评分' })).toBeVisible()
    expect(screen.getByRole('heading', { name: '评分结果' })).toBeVisible()
    expect(screen.getByText('91.4 分')).toBeVisible()
    expect(screen.getByText('内容完整度')).toBeVisible()
    expect(screen.getByRole('heading', { name: '为什么这样生成' })).toBeVisible()
    expect(screen.getByText('生成面向企业 Agent 产品落地与工作流交付的岗位')).toBeVisible()
    expect(screen.getByText(/结合真实参考岗位的智能体编排/)).toBeVisible()
    expect(screen.getByText('智能体应用工程师、AI 产品工程师')).toBeVisible()
    expect(screen.getByRole('heading', { name: '技能选择' })).toBeVisible()
    expect(screen.getByText('用于设计可恢复的任务流程并明确工具调用边界。')).toBeVisible()
    expect(screen.queryByText(/招聘时效/)).toBeNull()
    expect(screen.queryByText(/生成岗位是职业概念/)).toBeNull()
    expect(screen.queryByText('generated-role-quality/1.0.1')).toBeNull()
    expect(mockedGetJobEvidenceQuality).not.toHaveBeenCalled()
    expect(mockedGetJobQualityReasons).not.toHaveBeenCalled()
  })

  it('keeps the user direction for an older generated score without exposing its internal change record', async () => {
    const generatedQuality: GeneratedJobQualityScores = {
      evaluation_id: 'gjqe_legacy',
      rubric_version: 'generated_role_quality_v1.0',
      schema_version: '1.0.0',
      evaluator_version: 'generated-role-quality/1.0.0',
      score_scope: 'generated_role',
      score_status: 'scored',
      overall_score: 88,
      content_detail_score: 90,
      skill_profile_score: 86,
      direction_alignment_score: 88,
      scored_at: '2026-08-26T08:00:00Z',
      excluded_dimensions: ['temporal', 'extraction_evidence'],
      weights: { content_detail: 0.45, skill_profile: 0.35, direction_alignment: 0.2 },
      metrics: {
        definition_char_count: 220,
        responsibility_count: 5,
        responsibility_average_char_count: 44,
        scenario_count: 3,
        scenario_average_char_count: 36,
        skill_count: 10,
        required_skill_count: 8,
        preferred_skill_count: 2,
        skill_category_count: 3,
        direction_term_count: 3,
        covered_direction_term_count: 3,
        direction_term_coverage: 1,
        title_direction_aligned: true,
        direction_aligned_skill_ratio: 0.3,
      },
      findings: [],
      generation_basis: null,
      limitations: [],
    }
    mockedGetJob.mockResolvedValue({
      ...jobDetailFixture,
      job_id: 'job_generated_legacy',
      change_reason: '自然语言岗位生成直接发布 [directed-job-generation/1.4.0; model=test-model]: 生成医疗智能体架构岗位',
      generated_quality: generatedQuality,
    })

    render(<EvidenceQualityPage jobId="job_generated_legacy" onBack={() => undefined} />)

    expect(await screen.findByText('生成医疗智能体架构岗位')).toBeVisible()
    expect(screen.queryByText(/directed-job-generation/)).toBeNull()
    expect(screen.queryByText(/test-model/)).toBeNull()
  })

  it('keeps an older AI-generated job on the generation page when no score snapshot exists', async () => {
    mockedGetJob.mockResolvedValue({
      ...jobDetailFixture,
      job_id: 'job_generated_unscored',
      change_reason: '自然语言岗位生成直接发布 [directed-job-generation/1.1.0; model=test-model]: 生成企业智能体应用岗位',
      generated_quality: null,
    })

    render(<EvidenceQualityPage jobId="job_generated_unscored" onBack={() => undefined} />)

    expect(await screen.findByRole('heading', { name: '评分结果' })).toBeVisible()
    expect(screen.getByText('尚未评分')).toBeVisible()
    expect(screen.getByText('生成企业智能体应用岗位')).toBeVisible()
    expect(screen.getByRole('heading', { name: '为什么这样生成' })).toBeVisible()
    expect(mockedGetJobEvidenceQuality).not.toHaveBeenCalled()
    expect(mockedGetJobQualityReasons).not.toHaveBeenCalled()
  })

  it('renders fallback claims with original evidence without exposing source metadata or ids', async () => {
    const fallbackEvidence = {
      ...evidenceQualityReportFixture.evidence_excerpts[0],
      evidence_id: 'ev_fallback_original',
      segment_id: 'seg_fallback_original',
      text_span: '清洗后的片段不应单独展示',
      source_text: '这是需要展示的证据原文。',
      source_name: 'OfferIO JD XLSX sample 40 company 20260822',
      source_type: 'public_dataset' as const,
    }
    const fallbackReport: EvidenceQualityReport = {
      ...evidenceQualityReportFixture,
      report_mode: 'job_detail_fallback',
      job_name: '证据对应测试岗位',
      claim_support: [
        {
          ...evidenceQualityReportFixture.claim_support[0],
          claim_id: 'fallback_title_claim',
          claim_type: 'title',
          text: '证据对应测试岗位',
          referenced_segment_ids: ['seg_fallback_original'],
          valid_segment_ids: ['seg_fallback_original'],
          referenced_evidence_count: 1,
          valid_evidence_count: 1,
        },
        {
          ...evidenceQualityReportFixture.claim_support[1],
          claim_id: 'fallback_skill_claim',
          claim_type: 'skill',
          text: 'Python',
          requirement_type: 'required',
          referenced_segment_ids: ['seg_fallback_original'],
          valid_segment_ids: ['seg_fallback_original'],
          referenced_evidence_count: 1,
          valid_evidence_count: 1,
        },
      ],
      evidence_excerpts: [fallbackEvidence],
      sources: [],
      findings: [],
    }
    mockedGetJobEvidenceQuality.mockResolvedValue(fallbackReport)

    render(<EvidenceQualityPage jobId="job_fallback" onBack={() => undefined} />)

    expect(await screen.findByRole('heading', { name: '证据对应测试岗位的 JD 评分' })).toBeVisible()
    expect(screen.getByRole('heading', { name: '证据对照' })).toBeVisible()
    expect(screen.getByText('岗位标题')).toBeVisible()
    expect(screen.getByText('技能事实')).toBeVisible()
    expect(screen.getAllByText('这是需要展示的证据原文。')).toHaveLength(2)
    expect(screen.queryByText('清洗后的片段不应单独展示')).toBeNull()
    expect(screen.queryByText('OfferIO JD XLSX sample 40 company 20260822')).toBeNull()
    expect(screen.queryByText('job_detail_fallback')).toBeNull()
    // 降级报告同样给出结论，但每个维度都必须自陈「未评估」而不是编一个分数。
    const fallbackVerdict = screen.getByRole('heading', { name: '证据对照结论' }).closest('section')
    expect(fallbackVerdict).not.toBeNull()
    expect(within(fallbackVerdict as HTMLElement).getAllByText('未评估').length).toBeGreaterThan(0)
    expect(screen.queryByRole('heading', { name: '原子事实支持清单' })).toBeNull()
    expect(screen.queryByText('来源台账')).toBeNull()
    expect(screen.queryByText('策略说明')).toBeNull()
  })

  it('loads one dimension reason on demand and caches the detail without exposing segment ids', async () => {
    const user = userEvent.setup()
    const summary: JobQualityReasons = {
      available: true,
      evaluation_id: 'jdeval_preview_001',
      job_version_id: evidenceQualityReportFixture.job_version_id,
      rubric_version: 'jd_comprehensive_rubric_v3.0',
      score_as_of: '2026-08-11T08:00:00Z',
      score_status: 'scored',
      dimensions: [{
        key: 'content_quality',
        label: '内容质量',
        score: 88.5,
        weight: 30,
        summary: '职责描述存在笼统表述。',
        finding_count: 1,
        highest_severity: 'minor',
      }],
      selected_dimension: null,
      detail: null,
    }
    const detail: JobQualityReasons = {
      ...summary,
      selected_dimension: 'content_quality',
      detail: {
        key: 'content_quality',
        label: '内容质量',
        score: 88.5,
        weight: 30,
        summary: '职责描述存在笼统表述。',
        subscores: [{
          key: 'b2_responsibility_specificity',
          label: '职责具体性',
          score: 72,
          weight: 15,
        }],
        findings: [{
          finding_id: 'finding-1',
          severity: 'minor',
          detail: '职责描述过于笼统。',
          remediation: '补充可验证的职责边界。',
          source: 'rule',
          evidence_count: 1,
          evidence_available: true,
          evidence: [{ text: '负责平台建设' }],
        }],
        relations: [],
        relation_total: 0,
        relation_has_more: false,
        offset: 0,
        limit: 10,
        has_more: false,
      },
    }
    mockedGetJobQualityReasons
      .mockResolvedValueOnce(summary)
      .mockResolvedValueOnce(detail)

    render(
      <EvidenceQualityPage
        jobId={evidenceQualityReportFixture.job_id}
        onBack={() => undefined}
      />,
    )

    const contentQualityButton = await screen.findByRole('button', { name: /内容质量/ })
    await user.click(contentQualityButton)

    expect(await screen.findByText('职责描述过于笼统。')).toBeVisible()
    expect(screen.getByText('建议：补充可验证的职责边界。')).toBeVisible()
    expect(screen.getByText('负责平台建设')).toBeVisible()
    const reasonRegion = screen.getByRole('region', { name: '内容质量评分原因' })
    expect(within(reasonRegion).queryByText(/seg_/)).toBeNull()
    expect(mockedGetJobQualityReasons).toHaveBeenCalledTimes(2)
    expect(mockedGetJobQualityReasons.mock.calls[1]?.[1]).toMatchObject({
      dimension: 'content_quality',
      limit: 10,
      offset: 0,
      includeEvidence: true,
    })

    await user.click(contentQualityButton)
    await user.click(screen.getByRole('button', { name: /内容质量/ }))
    expect(mockedGetJobQualityReasons).toHaveBeenCalledTimes(2)
  })

  it('shows cross-source reuse evidence without treating same-source duplicates as plagiarism', async () => {
    const user = userEvent.setup()
    const summary: JobQualityReasons = {
      available: true,
      evaluation_id: 'jdeval_cross_source_001',
      job_version_id: evidenceQualityReportFixture.job_version_id,
      rubric_version: 'jd_comprehensive_rubric_v3.0',
      score_as_of: '2026-08-11T08:00:00Z',
      score_status: 'scored',
      dimensions: [{
        key: 'content_independence',
        label: '内容独立性',
        score: 17.5,
        weight: 15,
        summary: '检测到有方向证据支持的非模板内容复用关系。',
        finding_count: 1,
        highest_severity: 'major',
      }],
      selected_dimension: null,
      detail: null,
    }
    const detail: JobQualityReasons = {
      ...summary,
      selected_dimension: 'content_independence',
      detail: {
        key: 'content_independence',
        label: '内容独立性',
        score: 17.5,
        weight: 15,
        summary: '检测到有方向证据支持的非模板内容复用关系。',
        subscores: [{
          key: 'e_content_independence',
          label: '跨源内容独立性',
          score: 17.5,
          weight: 100,
        }],
        findings: [],
        relations: [{
          relation_type: 'CONTENT_DERIVED_FROM_CANDIDATE',
          status: 'auto_supported',
          direction: 'current_is_derived',
          explanation: '跨数据源比较显示当前 JD 发布时间更晚，且核心内容存在高比例复用，规则支持内容复用方向。',
          current: {
            title: 'AI 平台工程师',
            company: '示例科技',
            source_name: '企业官网',
            source_type: 'company_site',
            source_url: 'https://example.com/jobs/current',
            published_at: '2026-08-10T08:00:00Z',
            collected_at: '2026-08-10T09:00:00Z',
          },
          counterpart: {
            title: 'AI 平台开发工程师',
            company: '示例科技',
            source_name: '招聘平台',
            source_type: 'job_board',
            source_url: 'https://jobs.example.com/source',
            published_at: '2026-08-01T08:00:00Z',
            collected_at: '2026-08-01T09:00:00Z',
          },
          exact_content_match: false,
          copied_span_ratio: 0.82,
          ngram_jaccard: 0.78,
          semantic_similarity: 0.91,
          template_overlap_ratio: 0.12,
          chronology_confidence: 1,
          directional_derivation_risk_score: 82.5,
          current_evidence: [{ text: '负责 AI 平台建设与交付。' }],
          counterpart_evidence: [{ text: '负责 AI 平台建设及交付。' }],
        }],
        relation_total: 1,
        relation_has_more: false,
        offset: 0,
        limit: 10,
        has_more: false,
      },
    }
    mockedGetJobQualityReasons
      .mockResolvedValueOnce(summary)
      .mockResolvedValueOnce(detail)

    render(
      <EvidenceQualityPage
        jobId={evidenceQualityReportFixture.job_id}
        onBack={() => undefined}
      />,
    )

    await user.click(await screen.findByRole('button', { name: /内容独立性/ }))

    const relationRegion = await screen.findByRole('region', { name: '跨源内容复用证据' })
    expect(within(relationRegion).getByText('企业官网')).toBeVisible()
    expect(within(relationRegion).getByText('招聘平台')).toBeVisible()
    expect(within(relationRegion).getByText('负责 AI 平台建设与交付。')).toBeVisible()
    expect(within(relationRegion).getByText('负责 AI 平台建设及交付。')).toBeVisible()
    expect(within(relationRegion).getByText(/同一数据源内的重复、重发和版本记录只做去重治理/)).toBeVisible()
    expect(within(relationRegion).queryByText(/raw_/)).toBeNull()
  })

  it('keeps no-source, no-claim and unassessed states explicit', async () => {
    const emptyReport: EvidenceQualityReport = {
      ...evidenceQualityReportFixture,
      status: 'insufficient_evidence',
      overall_score: null,
      scope: {
        ...evidenceQualityReportFixture.scope,
        document_count: 0,
        evaluated_document_count: 0,
        source_count: 0,
        evaluated_source_count: 0,
        independent_source_count: 0,
      },
      dimensions: {
        ...evidenceQualityReportFixture.dimensions,
        cross_source: {
          ...evidenceQualityReportFixture.dimensions.cross_source,
          target_skill_count: 0,
          corroborated_skill_count: 0,
          single_source_skill_count: 0,
        },
        noise: {
          ...evidenceQualityReportFixture.dimensions.noise,
          segment_count: 0,
          warning_count: 0,
          penalized_warning_count: 0,
          noisy_document_count: 0,
        },
        freshness: {
          ...evidenceQualityReportFixture.dimensions.freshness,
          fresh_document_count: 0,
          unknown_document_count: 0,
        },
        duplication: {
          ...evidenceQualityReportFixture.dimensions.duplication,
          near_duplicate_document_count: 0,
          collapsed_document_count: 0,
        },
        grounding: {
          ...evidenceQualityReportFixture.dimensions.grounding,
          assessment: 'not_available',
          total_claim_count: 0,
          complete_claim_count: 0,
          partial_claim_count: 0,
          citation_coverage: null,
        },
      },
      claim_support: [],
      evidence_excerpts: [],
      sources: [],
      findings: [],
    }
    mockedGetJobEvidenceQuality.mockResolvedValue(emptyReport)

    render(<EvidenceQualityPage jobId="job_empty" onBack={() => undefined} />)

    expect(await screen.findByRole('heading', { name: '证据对照' })).toBeVisible()
    expect(screen.getByText('暂无可展示的证据对照。')).toBeVisible()
    // 没有来源、没有事实时，行动建议区必须明说「没有需要处理的问题」，
    // 不能整块消失让人以为页面坏了。
    const emptyActions = screen.getByRole('heading', { name: '问题与行动建议' }).closest('section')
    expect(emptyActions).not.toBeNull()
    expect(within(emptyActions as HTMLElement).getByText('本次评估没有需要处理的问题。')).toBeVisible()
    expect(screen.queryByRole('heading', { name: '原子事实支持清单' })).toBeNull()
    expect(screen.queryByRole('heading', { name: '来源台账' })).toBeNull()
  })

  it.each([
    [404, 'JOB_NOT_FOUND', '未找到 JD 评分'],
    [403, 'HTTP_403', '无权查看 JD 评分'],
  ] as const)('renders non-retryable %i errors', async (status, code, title) => {
    mockedGetJobEvidenceQuality.mockRejectedValue(
      new ApiRequestError(status, code, 'request failed'),
    )

    render(<EvidenceQualityPage jobId="job_error" onBack={() => undefined} />)

    expect(await screen.findByText(title)).toBeVisible()
    expect(screen.queryByRole('button', { name: '重新加载' })).toBeNull()
    expect(screen.getByRole('button', { name: '关闭并返回岗位详情' })).toBeVisible()
  })

  it('retries a network failure', async () => {
    const user = userEvent.setup()
    mockedGetJobEvidenceQuality
      .mockRejectedValueOnce(
        new ApiRequestError(0, 'NETWORK_ERROR', 'connection failed'),
      )
      .mockResolvedValueOnce(evidenceQualityReportFixture)

    render(<EvidenceQualityPage jobId="job_retry" onBack={() => undefined} />)

    expect(await screen.findByText('JD 评分服务暂不可用')).toBeVisible()
    await user.click(screen.getByRole('button', { name: '重新加载' }))
    expect(await screen.findByRole('heading', { name: 'AI 应用工程师的 JD 评分' })).toBeVisible()
    expect(mockedGetJobEvidenceQuality).toHaveBeenCalledTimes(2)
  })

  it('aborts the previous request and ignores its stale result', async () => {
    const first = deferred<EvidenceQualityReport>()
    const second = deferred<EvidenceQualityReport>()
    const jobSignals: AbortSignal[] = []
    mockedGetJob.mockImplementation((_jobId, signal) => {
      if (signal) jobSignals.push(signal)
      return Promise.resolve(jobDetailFixture)
    })
    mockedGetJobEvidenceQuality.mockImplementation((jobId) => {
      return jobId === 'job_first' ? first.promise : second.promise
    })
    const { rerender } = render(
      <EvidenceQualityPage jobId="job_first" onBack={() => undefined} />,
    )

    rerender(<EvidenceQualityPage jobId="job_second" onBack={() => undefined} />)
    second.resolve({
      ...evidenceQualityReportFixture,
      job_id: 'job_second',
      job_name: '新岗位',
    })
    expect(await screen.findByRole('heading', { name: '新岗位的 JD 评分' })).toBeVisible()
    first.resolve({
      ...evidenceQualityReportFixture,
      job_id: 'job_first',
      job_name: '旧岗位',
    })

    await waitFor(() => {
      expect(jobSignals[0]?.aborted).toBe(true)
      expect(screen.queryByRole('heading', { name: '旧岗位的 JD 评分' })).toBeNull()
    })
  })
})
