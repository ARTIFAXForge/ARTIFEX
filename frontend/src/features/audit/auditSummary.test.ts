import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { getAuditSummary } from './auditSummary.ts'
import type { AuditLogItem } from './types'

function makeAuditItem(overrides: Partial<AuditLogItem> = {}): AuditLogItem {
  return {
    audit_id: 'audit_test',
    actor_type: null,
    actor_id: null,
    action: 'unknown.action',
    resource_type: 'resource',
    resource_id: 'resource_001',
    before_data: null,
    after_data: null,
    request_id: null,
    created_at: '2026-07-09T10:30:00+08:00',
    ...overrides,
  }
}

describe('audit log human-readable summaries', () => {
  it('summarizes skill merges without exposing raw JSON', () => {
    const summary = getAuditSummary(
      makeAuditItem({
        action: 'skill.merge',
        resource_type: 'skill',
        resource_id: 'skill_python',
        before_data: {
          target_skill_id: 'skill_python',
          merged_skill_ids: ['skill_a', 'skill_z'],
        },
        after_data: {
          status: 'succeeded',
          reason: '同义技能',
        },
      }),
    )

    assert.equal(summary.label, '技能合并')
    assert.equal(summary.description, '合并 2 个技能')
    assert.equal(summary.outcome, 'succeeded')
    assert.equal(summary.reason, '同义技能')
  })

  it('summarizes review transitions from before and after status', () => {
    const summary = getAuditSummary(
      makeAuditItem({
        action: 'review.approve',
        resource_type: 'job_version',
        resource_id: 'jv_001',
        before_data: { status: 'needs_review' },
        after_data: { status: 'approved' },
      }),
    )

    assert.equal(summary.label, '审核通过')
    assert.equal(
      summary.description,
      '审核状态从待审核更新为已通过',
    )
    assert.equal(summary.outcome, 'approved')
  })

  it('keeps unknown actions human-readable without exposing internal codes', () => {
    const summary = getAuditSummary(
      makeAuditItem({
        action: 'policy.rule.rotated',
        resource_type: 'policy',
        resource_id: 'policy_001',
        after_data: {
          version: 3,
          owner: 'security',
        },
      }),
    )

    assert.equal(summary.label, '系统变更')
    assert.equal(summary.description, '记录了一项系统变更')
  })

  it('maps the open auth action family without filtering on action', () => {
    const summary = getAuditSummary(
      makeAuditItem({
        action: 'auth.sso.login.failure',
        resource_type: 'authentication',
        resource_id: 'reviewer@example.com',
        after_data: {
          result: 'failure',
          error_code: 'provider_timeout',
        },
      }),
    )

    assert.equal(summary.label, '认证事件')
    assert.equal(summary.description, '认证失败')
    assert.equal(summary.outcome, 'failure')
    assert.equal(summary.tone, 'danger')
  })

  it('falls back cleanly when merge and review details are absent', () => {
    const merge = getAuditSummary(makeAuditItem({ action: 'skill.merge' }))
    assert.equal(merge.description, '合并技能')
    assert.equal(merge.reason, null)
    assert.equal(merge.tone, 'neutral')

    const review = getAuditSummary(makeAuditItem({
      action: 'review.approve',
      after_data: { status: 'approved' },
    }))
    assert.equal(review.description, '审核通过')
    assert.equal(review.tone, 'success')
  })

  it('summarizes fixed audit actions and unknown status labels', () => {
    const revision = getAuditSummary(makeAuditItem({
      action: 'extraction_revision.created',
    }))
    assert.deepEqual(
      { label: revision.label, outcome: revision.outcome, tone: revision.tone },
      { label: '创建提取修订', outcome: 'created', tone: 'success' },
    )

    const login = getAuditSummary(makeAuditItem({
      action: 'auth.sso.login.success',
    }))
    assert.equal(login.label, '单点登录成功')

    const bulk = getAuditSummary(makeAuditItem({
      action: 'review_status.bulk_set',
      after_data: { target_status: 'custom_status' },
    }))
    assert.equal(bulk.description, '批量设置审核状态为已更新')
    assert.equal(bulk.outcome, 'custom_status')

    const bulkWithoutTarget = getAuditSummary(makeAuditItem({
      action: 'review_status.bulk_set',
    }))
    assert.equal(bulkWithoutTarget.description, '批量更新审核状态')
    assert.equal(bulkWithoutTarget.outcome, '已记录')
  })

  it('summarizes workspace lifecycle events in both languages', () => {
    const created = makeAuditItem({
      action: 'workspace.created',
      resource_type: 'workspace',
      resource_id: 'ws_research',
      after_data: { organization_id: 'org_example', name: 'Research' },
    })
    const createdZh = getAuditSummary(created)
    const createdEn = getAuditSummary(created, 'en-US')

    assert.equal(createdZh.description, '创建工作区「Research」')
    assert.equal(createdZh.outcome, 'created')
    assert.equal(createdZh.tone, 'success')
    assert.equal(createdEn.description, 'Created workspace “Research”')

    const deleted = getAuditSummary(makeAuditItem({
      action: 'workspace.deleted',
      resource_type: 'workspace',
      resource_id: 'ws_research',
      before_data: { organization_id: 'org_example', name: 'Research' },
      after_data: { deleted_at: '2026-09-01T10:30:00+08:00' },
    }))
    assert.equal(deleted.description, '删除工作区「Research」')
    assert.equal(deleted.outcome, 'deleted')
  })

  it('handles successful, unclassified and detail-free auth events', () => {
    const success = getAuditSummary(makeAuditItem({
      action: 'auth.password.login',
      after_data: { result: 'SUCCEEDED' },
    }))
    assert.equal(success.description, '认证成功')
    assert.equal(success.tone, 'success')

    const unclassified = getAuditSummary(makeAuditItem({
      action: 'auth.provider.callback',
      after_data: { result: 'pending' },
    }))
    assert.equal(unclassified.description, '认证结果已记录')
    assert.equal(unclassified.tone, 'neutral')

    const detailFree = getAuditSummary(makeAuditItem({
      action: 'auth.session.checked',
    }))
    assert.equal(detailFree.description, '记录一次认证事件')
  })

  it('distinguishes unknown operations with and without structured data', () => {
    const withoutData = getAuditSummary(makeAuditItem())
    assert.equal(withoutData.description, '记录了一项系统操作')

    const rejected = getAuditSummary(makeAuditItem({
      after_data: { status: 'rejected' },
    }))
    assert.equal(rejected.description, '记录了一项系统变更')
    assert.equal(rejected.tone, 'danger')
  })
})
