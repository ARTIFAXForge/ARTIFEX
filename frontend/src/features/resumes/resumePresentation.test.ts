import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { ApiRequestError } from '../../api/client.ts'
import type { CandidateResumeSkill, ResumeDetail } from './api.ts'
import {
  collectResumeWarnings,
  formatConfidence,
  formatExperienceMonths,
  getResumeErrorMessage,
  isResumeTerminalStatus,
  sortResumeSkillsForReview,
} from './resumePresentation.ts'

describe('resume presentation', () => {
  it('stops polling only for terminal statuses', () => {
    assert.equal(isResumeTerminalStatus('pending'), false)
    assert.equal(isResumeTerminalStatus('running'), false)
    assert.equal(isResumeTerminalStatus('succeeded'), true)
    assert.equal(isResumeTerminalStatus('failed'), true)
    assert.equal(isResumeTerminalStatus('cancelled'), true)
  })

  it('formats confidence and experience without inventing missing values', () => {
    assert.equal(formatConfidence(0.946), '95%')
    assert.equal(formatExperienceMonths(null), '未提取')
    assert.equal(formatExperienceMonths(8), '8 个月')
    assert.equal(formatExperienceMonths(26), '2 年 2 个月')
  })

  it('deduplicates warnings from the response and candidate profile', () => {
    const detail = {
      warnings: ['缺少联系方式', ' 技能年限不完整 '],
      candidate_profile: {
        warnings: ['缺少联系方式', ''],
      },
    } as ResumeDetail

    assert.deepEqual(collectResumeWarnings(detail), [
      '缺少联系方式',
      '技能年限不完整',
    ])
  })

  it('maps service error codes to actionable upload guidance', () => {
    const error = new ApiRequestError(413, 'FILE_TOO_LARGE', 'too large')

    assert.equal(
      getResumeErrorMessage(error),
      '文件超过当前服务允许的大小，请压缩后重新上传',
    )
  })

  it('sorts skills into a stable review-first order without mutating the response', () => {
    const skills = [
      { skill_name: '已识别 A', resolution_status: 'resolved' },
      { skill_name: '待审核 A', resolution_status: 'needs_review' },
      { skill_name: '待审核 B', resolution_status: 'needs_review' },
      { skill_name: '未映射', resolution_status: 'unresolved' },
      { skill_name: '有歧义', resolution_status: 'ambiguous' },
    ] as CandidateResumeSkill[]

    assert.deepEqual(
      sortResumeSkillsForReview(skills).map((skill) => skill.skill_name),
      ['待审核 A', '待审核 B', '有歧义', '未映射', '已识别 A'],
    )
    assert.deepEqual(
      skills.map((skill) => skill.skill_name),
      ['已识别 A', '待审核 A', '待审核 B', '未映射', '有歧义'],
    )
  })
})
