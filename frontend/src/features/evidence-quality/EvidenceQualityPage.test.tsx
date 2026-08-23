import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiRequestError } from '../../api/client.ts'
import { getJobEvidenceQuality } from './api.ts'
import { EvidenceQualityPage } from './EvidenceQualityPage.tsx'
import { evidenceQualityReportFixture } from './testFixtures.ts'
import type { EvidenceQualityReport } from './types.ts'

vi.mock('./api.ts', () => ({
  getJobEvidenceQuality: vi.fn(),
}))

const mockedGetJobEvidenceQuality = vi.mocked(getJobEvidenceQuality)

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
  mockedGetJobEvidenceQuality.mockResolvedValue(evidenceQualityReportFixture)
})

describe('EvidenceQualityPage', () => {
  it('renders the five dimensions, atomic facts, safe source ledger and evidence excerpts', async () => {
    const user = userEvent.setup()
    render(
      <EvidenceQualityPage
        jobId={evidenceQualityReportFixture.job_id}
        onBack={() => undefined}
      />,
    )

    expect(await screen.findByRole('heading', { name: 'AI 应用工程师的 JD 评分' })).toBeVisible()
    expect(screen.getByRole('heading', { name: 'JD 综合评分' })).toBeVisible()
    expect(screen.getByText('91 分')).toBeVisible()
    expect(screen.getByText('数据记录')).toBeVisible()
    expect(screen.getByText('内容独立性')).toBeVisible()
    expect(screen.getByRole('heading', { name: '证据对照' })).toBeVisible()
    expect(screen.getByText('68 分')).toBeVisible()
    expect(screen.getByText(/策略质量分，不是真值概率或正确率/)).toBeVisible()
    expect(screen.getByText('semantic_verification=not_assessed')).toBeVisible()
    expect(screen.getByText(/引用完整≠事实正确/)).toBeVisible()
    expect(screen.getByText(/boilerplate_ratio_high × 1（计分）/)).toBeVisible()
    expect(screen.getByText(/每份文档最多使用 20,000 个规范化字符/)).toBeVisible()
    expect(screen.getByText(/完整 shingle Jaccard/)).toBeVisible()

    for (const heading of [
      '交叉佐证',
      '清洗噪声',
      '时效',
      '近重复与疑似转载',
      '引用完整性',
    ]) {
      expect(screen.getByRole('heading', { name: heading })).toBeVisible()
    }

    expect(screen.getByText('岗位标题')).toBeVisible()
    expect(screen.getByText('技能事实')).toBeVisible()
    const sourceLedger = screen.getByRole('heading', { name: '来源台账' })
      .closest('section')
    expect(sourceLedger).not.toBeNull()
    expect(within(sourceLedger as HTMLElement).getByText(/raw_job_001$/)).toBeVisible()
    expect(within(sourceLedger as HTMLElement).getByText(/raw_job_001_copy$/)).toBeVisible()
    expect(
      within(sourceLedger as HTMLElement).getAllByText('配置等级：中'),
    ).toHaveLength(2)
    expect(within(sourceLedger as HTMLElement).getByText('sha256:preview-source-one')).toBeVisible()
    expect(screen.getByRole('link', { name: '示例招聘网站' })).toHaveAttribute(
      'href',
      'https://jobs.example.com/positions/AI-001',
    )
    expect(screen.getByText('不安全来源文本')).toBeVisible()
    expect(screen.queryByRole('link', { name: '不安全来源文本' })).toBeNull()

    const evidenceDisclosures = screen.getAllByText(/查看证据原文与来源定位/)
    expect(evidenceDisclosures).toHaveLength(2)
    await user.click(evidenceDisclosures[1] as HTMLElement)
    expect(screen.getAllByText('熟悉 Python，有大模型应用开发经验。').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText(/seg_python_missing/).length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText(/group_preview_a/).length).toBeGreaterThanOrEqual(1)
  })

  it('pairs fallback claims with original evidence without exposing source metadata or ids', async () => {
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
    expect(screen.getByRole('heading', { name: '证据原文' })).toBeVisible()
    expect(screen.getByText('岗位标题')).toBeVisible()
    expect(screen.getByText('技能事实')).toBeVisible()
    expect(screen.getAllByText('这是需要展示的证据原文。')).toHaveLength(2)
    expect(screen.queryByText('清洗后的片段不应单独展示')).toBeNull()
    expect(screen.queryByText('OfferIO JD XLSX sample 40 company 20260822')).toBeNull()
    expect(screen.queryByText('job_detail_fallback')).toBeNull()
    expect(screen.queryByText('来源台账')).toBeNull()
    expect(screen.queryByText('问题与行动建议')).toBeNull()
    expect(screen.queryByText('策略说明')).toBeNull()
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

    expect(await screen.findByText('未评分')).toBeVisible()
    expect(screen.getByText('暂无可检查的原子事实')).toBeVisible()
    expect(screen.getByText('没有可展示的来源')).toBeVisible()
    expect(screen.getByText('没有返回问题项')).toBeVisible()
    expect(screen.getAllByText('尚未评估').length).toBeGreaterThanOrEqual(4)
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
    const signals: AbortSignal[] = []
    mockedGetJobEvidenceQuality.mockImplementation((jobId, signal) => {
      if (signal) signals.push(signal)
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
      expect(signals[0]?.aborted).toBe(true)
      expect(screen.queryByRole('heading', { name: '旧岗位的 JD 评分' })).toBeNull()
    })
  })
})
