import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { buildResumeSkillCandidatesPath } from './api.ts'
import {
  buildApproveFormDefaults,
  formatConfidence,
  getResumeSkillReviewStatusLabel,
  isResumeSkillCandidateActionable,
  validateApproveForm,
  validateRejectForm,
  type ApproveFormValues,
} from './reviewLogic.ts'
import type { ResumeSkillReviewCandidate } from './types.ts'

function makeCandidate(
  overrides: Partial<ResumeSkillReviewCandidate> = {},
): ResumeSkillReviewCandidate {
  return {
    candidate_id: 'cand_1',
    proposed_name: 'Kubernetes 运维',
    normalized_name: 'kubernetes_yun_wei',
    proposed_category: 'infrastructure_network',
    confidence: 0.82,
    status: 'pending',
    occurrence_count: 3,
    evidence_examples: [],
    approved_resume_skill_id: null,
    reviewed_by: null,
    review_note: null,
    reviewed_at: null,
    created_at: '2026-08-01T02:00:00Z',
    updated_at: '2026-08-01T02:00:00Z',
    ...overrides,
  }
}

const emptyForm: ApproveFormValues = {
  canonicalName: '',
  category: '',
  description: '',
  aliasesText: '',
  note: '',
}

describe('resume skill candidate list path', () => {
  it('builds the runtime path with stable pagination defaults', () => {
    assert.equal(
      buildResumeSkillCandidatesPath(),
      '/resume-skill-candidates?page=1&page_size=20',
    )
  })

  it('encodes the status filter alongside pagination', () => {
    assert.equal(
      buildResumeSkillCandidatesPath({ page: 2, pageSize: 50, status: 'pending' }),
      '/resume-skill-candidates?page=2&page_size=50&status=pending',
    )
  })
})

describe('resume skill approve validation', () => {
  it('requires a canonical name and a category', () => {
    const result = validateApproveForm(emptyForm)
    assert.equal(result.ok, false)
    if (result.ok) return
    assert.equal(result.errors.canonicalName, '请填写规范技能名称')
    assert.equal(result.errors.category, '请选择技能分类')
  })

  it('omits optional fields instead of sending empty strings', () => {
    const result = validateApproveForm({
      ...emptyForm,
      canonicalName: '  Kubernetes  ',
      category: 'infrastructure_network',
    })
    assert.equal(result.ok, true)
    if (!result.ok) return
    assert.deepEqual(result.value, {
      canonical_name: 'Kubernetes',
      category: 'infrastructure_network',
    })
  })

  it('splits aliases on newlines and both comma styles', () => {
    const result = validateApproveForm({
      ...emptyForm,
      canonicalName: 'Kubernetes',
      category: 'infrastructure_network',
      aliasesText: 'K8s，k8s 集群\nKube、容器编排',
    })
    assert.equal(result.ok, true)
    if (!result.ok) return
    assert.deepEqual(result.value.aliases, [
      'K8s',
      'k8s 集群',
      'Kube',
      '容器编排',
    ])
  })

  it('rejects aliases that repeat case-insensitively', () => {
    const result = validateApproveForm({
      ...emptyForm,
      canonicalName: 'Kubernetes',
      category: 'infrastructure_network',
      aliasesText: 'K8s, k8s',
    })
    assert.equal(result.ok, false)
    if (result.ok) return
    assert.equal(result.errors.aliasesText, '别名不能重复')
  })

  it('rejects a canonical name beyond the server limit', () => {
    const result = validateApproveForm({
      ...emptyForm,
      canonicalName: 'x'.repeat(201),
      category: 'data_ai',
    })
    assert.equal(result.ok, false)
    if (result.ok) return
    assert.equal(result.errors.canonicalName, '规范名称不能超过 200 个字符')
  })

  it('carries the note through when provided', () => {
    const result = validateApproveForm({
      ...emptyForm,
      canonicalName: 'SQL',
      category: 'data_ai',
      description: '  结构化查询  ',
      note: '  证据充分  ',
    })
    assert.equal(result.ok, true)
    if (!result.ok) return
    assert.equal(result.value.description, '结构化查询')
    assert.equal(result.value.note, '证据充分')
  })
})

describe('resume skill reject validation', () => {
  it('requires a note', () => {
    const result = validateRejectForm('   ')
    assert.equal(result.ok, false)
    if (result.ok) return
    assert.equal(result.errors.note, '驳回必须填写理由')
  })

  it('trims the note before sending', () => {
    const result = validateRejectForm('  证据不足  ')
    assert.equal(result.ok, true)
    if (!result.ok) return
    assert.deepEqual(result.value, { note: '证据不足' })
  })
})

describe('resume skill candidate presentation', () => {
  it('only allows a decision on pending candidates', () => {
    assert.equal(isResumeSkillCandidateActionable(makeCandidate()), true)
    assert.equal(
      isResumeSkillCandidateActionable(makeCandidate({ status: 'approved' })),
      false,
    )
    assert.equal(
      isResumeSkillCandidateActionable(makeCandidate({ status: 'rejected' })),
      false,
    )
  })

  it('labels each server status and reports unknown values honestly', () => {
    assert.equal(getResumeSkillReviewStatusLabel('pending'), '待复核')
    assert.equal(getResumeSkillReviewStatusLabel('approved'), '已通过')
    assert.equal(getResumeSkillReviewStatusLabel('rejected'), '已驳回')
    assert.equal(
      getResumeSkillReviewStatusLabel('escalated'),
      '未知状态（escalated）',
    )
  })

  it('renders confidence as a whole percentage', () => {
    assert.equal(formatConfidence(0.826), '83%')
    assert.equal(formatConfidence(0), '0%')
    assert.equal(formatConfidence(1), '100%')
  })

  it('seeds the approve form from the candidate proposal', () => {
    assert.deepEqual(buildApproveFormDefaults(makeCandidate()), {
      canonicalName: 'Kubernetes 运维',
      category: 'infrastructure_network',
      description: '',
      aliasesText: '',
      note: '',
    })
  })

  it('leaves the category unselected when the server proposed none', () => {
    const defaults = buildApproveFormDefaults(
      makeCandidate({ proposed_category: null }),
    )
    assert.equal(defaults.category, '')
  })
})
