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
      '审核状态从 needs_review 更新为 approved',
    )
    assert.equal(summary.outcome, 'approved')
  })

  it('keeps unknown actions raw and falls back to a short field summary', () => {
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

    assert.equal(summary.label, 'policy.rule.rotated')
    assert.equal(summary.description, '记录 policy，字段：version、owner')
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
    assert.equal(summary.description, '认证结果为 failure')
    assert.equal(summary.outcome, 'failure')
    assert.equal(summary.tone, 'danger')
  })
})
