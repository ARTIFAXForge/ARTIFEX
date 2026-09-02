import type { AuditJsonObject, AuditLogItem } from './types'
import type { LanguagePreference } from '../settings/settingsPreferences'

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

function readOutcome(item: AuditLogItem, english: boolean): string {
  const explicitOutcome =
    readString(item.after_data, 'status') ??
    readString(item.after_data, 'result')

  if (explicitOutcome) {
    return explicitOutcome
  }

  switch (item.action) {
    case 'extraction_revision.created':
    case 'workspace.created':
      return 'created'
    case 'workspace.deleted':
      return 'deleted'
    case 'review_status.bulk_set':
      return readString(item.after_data, 'target_status') ?? (english ? 'recorded' : '已记录')
    default:
      return english ? 'recorded' : '已记录'
  }
}

const statusLabels: Record<string, string> = {
  approved: '已通过',
  archived: '已归档',
  draft: '草稿',
  needs_review: '待审核',
  published: '已发布',
  rejected: '已驳回',
}

const authenticationResultLabels: Record<string, string> = {
  failed: '失败',
  failure: '失败',
  success: '成功',
  succeeded: '成功',
}

const statusLabelsEnglish: Record<string, string> = {
  approved: 'Approved',
  archived: 'Archived',
  draft: 'Draft',
  needs_review: 'Needs review',
  published: 'Published',
  rejected: 'Rejected',
}

function formatStatus(value: string, english: boolean): string {
  return (english ? statusLabelsEnglish : statusLabels)[value] ?? (english ? 'Updated' : '已更新')
}
function readUnknownFieldSummary(item: AuditLogItem, english: boolean): string {
  return item.before_data !== null || item.after_data !== null
    ? english ? 'Recorded a system change' : '记录了一项系统变更'
    : english ? 'Recorded a system action' : '记录了一项系统操作'
}

export function getAuditSummary(
  item: AuditLogItem,
  language: LanguagePreference = 'zh-CN',
): AuditSummary {
  const english = language === 'en-US'
  const outcome = readOutcome(item, english)

  switch (item.action) {
    case 'workspace.created': {
      const workspaceName = readString(item.after_data, 'name')
      return {
        label: english ? 'Workspace created' : '创建工作区',
        description: workspaceName
          ? english ? `Created workspace “${workspaceName}”` : `创建工作区「${workspaceName}」`
          : english ? 'Created a workspace' : '创建工作区',
        outcome,
        tone: getTone(outcome),
        reason: null,
      }
    }
    case 'workspace.deleted': {
      const workspaceName = readString(item.before_data, 'name')
      return {
        label: english ? 'Workspace deleted' : '删除工作区',
        description: workspaceName
          ? english ? `Deleted workspace “${workspaceName}”` : `删除工作区「${workspaceName}」`
          : english ? 'Deleted a workspace' : '删除工作区',
        outcome,
        tone: getTone(outcome),
        reason: null,
      }
    }
    case 'skill.merge': {
      const mergedCount = readArrayLength(item.before_data, 'merged_skill_ids')
      const description =
        mergedCount === null
          ? english ? 'Merged skills' : '合并技能'
          : english ? `Merged ${mergedCount} skills` : `合并 ${mergedCount} 个技能`
      const reason = readString(item.after_data, 'reason')

      return {
        label: english ? 'Skill merge' : '技能合并',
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
          ? english
            ? `Review status changed from ${formatStatus(fromStatus, true)} to ${formatStatus(toStatus, true)}`
            : `审核状态从${formatStatus(fromStatus, false)}更新为${formatStatus(toStatus, false)}`
          : english ? 'Review approved' : '审核通过'

      return {
        label: english ? 'Review approved' : '审核通过',
        description,
        outcome,
        tone: getTone(outcome),
        reason: null,
      }
    }
    case 'extraction_revision.created':
      return {
        label: english ? 'Extraction revision created' : '创建提取修订',
        description: english ? 'Created an extraction revision' : '创建提取修订',
        outcome,
        tone: getTone(outcome),
        reason: null,
      }
    case 'auth.sso.login.success':
      return {
        label: english ? 'Single sign-on succeeded' : '单点登录成功',
        description: english ? 'Completed a single sign-on' : '完成一次单点登录',
        outcome,
        tone: getTone(outcome),
        reason: null,
      }
    case 'review_status.bulk_set': {
      const targetStatus = readString(item.after_data, 'target_status')

      return {
        label: english ? 'Bulk review status update' : '批量更新审核状态',
        description: targetStatus
          ? english
            ? `Set review status to ${formatStatus(targetStatus, true)} in bulk`
            : `批量设置审核状态为${formatStatus(targetStatus, false)}`
          : english ? 'Updated review status in bulk' : '批量更新审核状态',
        outcome,
        tone: getTone(outcome),
        reason: null,
      }
    }
    default:
      if (item.action.startsWith('auth.')) {
        const result = readString(item.after_data, 'result')

        return {
          label: english ? 'Authentication event' : '认证事件',
          description: result
            ? english
              ? `Authentication ${result.toLowerCase()}`
              : `认证${authenticationResultLabels[result.toLowerCase()] ?? '结果已记录'}`
            : english ? 'Recorded an authentication event' : '记录一次认证事件',
          outcome,
          tone: getTone(outcome),
          reason: null,
        }
      }

      return {
        label: english ? 'System change' : '系统变更',
        description: readUnknownFieldSummary(item, english),
        outcome,
        tone: getTone(outcome),
        reason: null,
      }
  }
}
