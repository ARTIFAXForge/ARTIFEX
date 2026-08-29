import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import type { ResumeDetail } from '../candidate-workflow/types.ts'
import { toReviewExperience, toReviewResume } from './adapters.ts'

const detail: ResumeDetail = {
  resume_id: 'resume_1',
  file_name: '张明_简历.pdf',
  parse_status: 'succeeded',
  candidate_profile: {
    schema_version: '3.0.0',
    education: [{ school: '示例大学', degree: '硕士', period: '2020–2023' }],
    work_experience_years: 3,
    work_experiences: [
      { company: '示例科技', role: '算法工程师', start: '2023', end: '至今' },
    ],
    project_experiences: [],
    skills: [
      {
        resume_run_skill_id: 'rrskill_python',
        resume_skill_id: 'rskill_python',
        skill_name: 'Python',
        category: 'language',
        level: '熟练',
        experience_months: 36,
        confidence: 0.72,
        evidence_segment_ids: ['seg_1'],
        evidence_text: '使用 Python 构建异步任务服务',
        resolution_status: 'resolved',
        resolution_method: 'exact_name',
        mapped_job_skills: [],
        review_status: 'unreviewed',
      },
    ],
    overall_confidence: 0.84,
    warnings: ['部分日期需人工核对'],
  },
  warnings: [],
  failure: null,
}

describe('resume review adapter', () => {
  it('uses skill evidence as anchors and keeps unsupported field confidence null', () => {
    const review = toReviewResume(detail, 0.9, null, null)

    assert.deepEqual(review.anchors, [
      {
        id: 'anchor_0',
        label: 'Python',
        snippet: '使用 Python 构建异步任务服务',
        skill_id: 'rrskill_python',
        state: 'review',
      },
    ])
    assert.ok(review.basic_fields.every((field) => field.confidence === null))
    assert.equal(review.experiences[0].title, '示例科技 · 算法工程师')
    assert.equal(review.pending_count, 1)
  })

  it('keeps the server’s explicit null confidence out of the 0% bucket', () => {
    // 后端 _build_basic_fields 对每个字段硬编码 confidence: null，即「无字段级
    // 置信度」。Number(null) === 0 曾把它推导成 0，页面据此渲染出伪造的「0%」。
    const withServerFields: ResumeDetail = {
      ...detail,
      review: {
        basic_fields: [
          { key: 'name', label: '姓名', value: '张明', confidence: null, confirmed: true },
          { key: 'degree', label: '最高学历', value: '硕士', confirmed: false },
          { key: 'years', label: '工作年限', value: '3 年', confidence: '', confirmed: false },
        ],
      },
    }
    const review = toReviewResume(withServerFields, 0.9, null, null)

    assert.deepEqual(
      review.basic_fields.map((field) => field.confidence),
      [null, null, null],
    )
  })

  it('still reads a real confidence, including a genuine zero', () => {
    const withRealConfidence: ResumeDetail = {
      ...detail,
      review: {
        basic_fields: [
          { key: 'name', label: '姓名', value: '张明', confidence: 0, confirmed: false },
          { key: 'degree', label: '最高学历', value: '硕士', confidence: 0.76, confirmed: false },
        ],
      },
    }
    const review = toReviewResume(withRealConfidence, 0.9, null, null)

    assert.deepEqual(
      review.basic_fields.map((field) => field.confidence),
      [0, 0.76],
    )
  })

  it('keeps a reviewed experience value after the detail is reloaded', () => {
    const experience = toReviewExperience({
      company: '旧公司',
      role: '旧职位',
      review_value: '新公司 · 新职位',
      review_status: 'confirmed',
    }, 0)

    assert.equal(experience.title, '新公司 · 新职位')
    assert.equal(experience.status, 'confirmed')
  })
})
