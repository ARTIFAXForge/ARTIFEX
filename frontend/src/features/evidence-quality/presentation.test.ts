import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { ApiRequestError } from '../../api/client.ts'
import {
  formatCleaningWarningCounts,
  formatEvidenceScore,
  formatJdScore,
  formatTrustLevel,
  getSafeSourceUrl,
  presentJdQualityDimensions,
  presentEvidenceDimensions,
  presentEvidenceQualityError,
} from './presentation.ts'
import { evidenceQualityReportFixture } from '../../test/evidenceQualityReportFixture.ts'

describe('evidence quality presentation', () => {
  it('presents the backend JD v3 score without converting its 0-100 scale', () => {
    assert.equal(formatJdScore(91), '91 分')
    assert.equal(formatJdScore(88.5), '88.5 分')
    assert.equal(formatJdScore(null), '未评分')
    assert.deepEqual(
      presentJdQualityDimensions(evidenceQualityReportFixture.jd_quality)
        .map(({ key, value }) => ({ key, value })),
      [
        { key: 'data_record_score', value: 83 },
        { key: 'content_quality_score', value: 88.5 },
        { key: 'extraction_evidence_score', value: 94 },
        { key: 'temporal_score', value: 93.5 },
        { key: 'content_independence_score', value: 100 },
      ],
    )
  })

  it('keeps every dimension unassessed in the job-detail fallback', () => {
    const report = {
      ...evidenceQualityReportFixture,
      report_mode: 'job_detail_fallback' as const,
    }
    const dimensions = presentEvidenceDimensions(report)

    assert.ok(dimensions.every((dimension) => dimension.status === 'not_assessed'))
    assert.ok(dimensions.every((dimension) => dimension.keyValue !== '100 分'))
  })

  it('derives all five statuses without inventing backend status fields', () => {
    const dimensions = presentEvidenceDimensions(evidenceQualityReportFixture)

    assert.deepEqual(
      dimensions.map(({ key, status }) => ({ key, status })),
      [
        { key: 'cross_source', status: 'review_required' },
        { key: 'noise', status: 'review_required' },
        { key: 'freshness', status: 'review_required' },
        { key: 'duplication', status: 'review_required' },
        { key: 'grounding', status: 'review_required' },
      ],
    )
  })

  it('keeps empty and unavailable dimensions explicitly unassessed', () => {
    const dimensions = presentEvidenceDimensions({
      ...evidenceQualityReportFixture,
      scope: {
        ...evidenceQualityReportFixture.scope,
        document_count: 0,
        evaluated_document_count: 0,
      },
      dimensions: {
        ...evidenceQualityReportFixture.dimensions,
        cross_source: {
          ...evidenceQualityReportFixture.dimensions.cross_source,
          target_skill_count: 0,
        },
        grounding: {
          ...evidenceQualityReportFixture.dimensions.grounding,
          assessment: 'not_available',
          citation_coverage: null,
        },
      },
    })

    assert.equal(dimensions.every(({ status }) => status === 'not_assessed'), true)
    assert.equal(formatEvidenceScore(null), '未评分')
  })

  it('does not present low-grade sources or missing cleaning results as reliable', () => {
    const dimensions = presentEvidenceDimensions({
      ...evidenceQualityReportFixture,
      dimensions: {
        ...evidenceQualityReportFixture.dimensions,
        cross_source: {
          ...evidenceQualityReportFixture.dimensions.cross_source,
          corroborated_skill_count: 2,
          single_source_skill_count: 0,
          unsupported_skill_count: 0,
          requirement_conflict_count: 0,
          trusted_independent_source_count: 0,
          low_trust_only: true,
        },
        noise: {
          ...evidenceQualityReportFixture.dimensions.noise,
          noisy_document_count: 0,
          missing_result_document_count: 1,
        },
      },
    })

    assert.equal(
      dimensions.find(({ key }) => key === 'cross_source')?.status,
      'review_required',
    )
    assert.equal(
      dimensions.find(({ key }) => key === 'noise')?.status,
      'review_required',
    )
  })

  it('keeps an incomplete near-duplicate comparison in review', () => {
    const dimensions = presentEvidenceDimensions({
      ...evidenceQualityReportFixture,
      dimensions: {
        ...evidenceQualityReportFixture.dimensions,
        duplication: {
          ...evidenceQualityReportFixture.dimensions.duplication,
          exact_duplicate_document_count: 0,
          near_duplicate_document_count: 0,
          same_origin_document_count: 0,
          collapsed_document_count: 0,
        },
      },
      policy: {
        ...evidenceQualityReportFixture.policy,
        comparison_truncated: false,
        comparison_text_truncated_document_count: 1,
      },
    })

    assert.equal(
      dimensions.find(({ key }) => key === 'duplication')?.status,
      'review_required',
    )
  })

  it('only accepts HTTP(S) source URLs', () => {
    assert.equal(
      getSafeSourceUrl('https://example.com/jobs/1'),
      'https://example.com/jobs/1',
    )
    assert.equal(getSafeSourceUrl('javascript:alert(1)'), null)
    assert.equal(getSafeSourceUrl('not a URL'), null)
    assert.equal(getSafeSourceUrl(null), null)
  })

  it('keeps warning codes, scoring policy and configured trust labels auditable', () => {
    assert.equal(
      formatCleaningWarningCounts(
        { duplicate_segments_removed: 2, html_markup_removed: 1 },
        ['html_markup_removed'],
      ),
      'duplicate_segments_removed × 2（计分）；html_markup_removed × 1（不计分）',
    )
    assert.equal(formatTrustLevel('high'), '配置等级：高')
  })

  it('distinguishes 404, 403 and retryable network failures', () => {
    assert.deepEqual(
      presentEvidenceQualityError(
        new ApiRequestError(404, 'JOB_NOT_FOUND', '岗位不存在'),
      ),
      {
        title: '未找到 JD 评分',
        message: '该岗位不存在，或当前工作区无法读取该岗位。',
        retryable: false,
      },
    )
    assert.equal(
      presentEvidenceQualityError(
        new ApiRequestError(403, 'HTTP_403', '无权访问'),
      ).retryable,
      false,
    )
    assert.equal(
      presentEvidenceQualityError(
        new ApiRequestError(0, 'NETWORK_ERROR', '连接失败'),
      ).retryable,
      true,
    )
  })
})
