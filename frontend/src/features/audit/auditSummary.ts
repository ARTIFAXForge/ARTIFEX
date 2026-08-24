import type { AuditJsonObject, AuditLogItem } from './types'

export type AuditOutcomeTone = 'success' | 'danger' | 'neutral'

export type AuditSummary = {
  label: string
  description: string
  outcome: string
  tone: AuditOutcomeTone
  reason: string | null
}

function readString(
  data: AuditJsonObject | null,
  key: string,
): string | null {
  const value = data?.[key]
  return typeof value === 'string' ? value : null
}

function readArrayLength(
  data: AuditJsonObject | null,
  key: string,
): number | null {
  const value = data?.[key]
  return Array.isArray(value) ? value.length : null
}

function getTone(outcome: string): AuditOutcomeTone {
  const normalized = outcome.toLowerCase()

  if (
    ['succeeded', 'approved', 'success', 'created', 'published', 'completed'].some(
      (value) => normalized === value,
    )
  ) {
    return 'success'
  }

  if (
    normalized.includes('fail') ||
    normalized.includes('error') ||
    normalized.includes('reject')
  ) {
    return 'danger'
  }

  return 'neutral'
}

function readOutcome(item: AuditLogItem): string {
  const explicitOutcome =
    readString(item.after_data, 'status') ??
    readString(item.after_data, 'result')

  if (explicitOutcome) {
    return explicitOutcome
  }

  switch (item.action) {
    case 'extraction_revision.created':
      return 'created'
    case 'review_status.bulk_set':
      return readString(item.after_data, 'target_status') ?? '已记录'
    default:
      return '已记录'
  }
}
function readUnknownFieldSummary(item: AuditLogItem): string {
  const afterKeys = item.after_data ? Object.keys(item.after_data).slice(0, 3) : []

  if (afterKeys.length > 0) {
    return `记录 ${item.resource_type}，字段：${afterKeys.join('、')}`
  }

  if (item.before_data !== null || item.after_data !== null) {
    return `记录 ${item.resource_type} 的变更`
  }

  return `记录 ${item.resource_type}`
}

export function getAuditSummary(item: AuditLogItem): AuditSummary {
  const outcome = readOutcome(item)

  switch (item.action) {
    case 'skill.merge': {
      const mergedCount = readArrayLength(item.before_data, 'merged_skill_ids')
      const description =
        mergedCount === null
          ? '合并技能'
          : `合并 ${mergedCount} 个技能`
      const reason = readString(item.after_data, 'reason')

      return {
        label: '技能合并',
        description,
        outcome,
        tone: getTone(outcome),
        reason,
      }
    }
    case 'review.approve': {
      const fromStatus = readString(item.before_data, 'status')
      const toStatus = readString(item.after_data, 'status')
      const description =
        fromStatus && toStatus
          ? `审核状态从 ${fromStatus} 更新为 ${toStatus}`
          : '审核通过'

      return {
        label: '审核通过',
        description,
        outcome,
        tone: getTone(outcome),
        reason: null,
      }
    }
    case 'extraction_revision.created':
      return {
        label: '创建提取修订',
        description: '创建提取修订',
        outcome,
        tone: getTone(outcome),
        reason: null,
      }
    case 'auth.sso.login.success':
      return {
        label: '单点登录成功',
        description: '完成一次单点登录',
        outcome,
        tone: getTone(outcome),
        reason: null,
      }
    case 'review_status.bulk_set': {
      const targetStatus = readString(item.after_data, 'target_status')

      return {
        label: '批量更新审核状态',
        description: targetStatus
          ? `批量设置审核状态为 ${targetStatus}`
          : '批量更新审核状态',
        outcome,
        tone: getTone(outcome),
        reason: null,
      }
    }
    default:
      if (item.action.startsWith('auth.')) {
        const result = readString(item.after_data, 'result')

        return {
          label: '认证事件',
          description: result
            ? `认证结果为 ${result}`
            : `记录认证事件 ${item.action}`,
          outcome,
          tone: getTone(outcome),
          reason: null,
        }
      }

      return {
        label: item.action,
        description: readUnknownFieldSummary(item),
        outcome,
        tone: getTone(outcome),
        reason: null,
      }
  }
}
