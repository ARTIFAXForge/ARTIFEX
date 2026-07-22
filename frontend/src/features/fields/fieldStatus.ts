import type { OccupationFieldStatus } from './api'

export type OccupationFieldStatusTone =
  | 'draft'
  | 'needs-review'
  | 'approved'
  | 'rejected'
  | 'published'
  | 'archived'
  | 'unknown'

export type OccupationFieldStatusMeta = {
  label: string
  tone: OccupationFieldStatusTone
  scope: string
}

const occupationFieldStatusMeta: Record<
  OccupationFieldStatus,
  OccupationFieldStatusMeta
> = {
  draft: {
    label: '草稿',
    tone: 'draft',
    scope: '尚未提交审核，可修改基本信息',
  },
  needs_review: {
    label: '待审核',
    tone: 'needs-review',
    scope: '已进入统一审核队列，等待审核结论',
  },
  approved: {
    label: '已通过',
    tone: 'approved',
    scope: '审核已通过，等待发布',
  },
  rejected: {
    label: '已驳回',
    tone: 'rejected',
    scope: '审核未通过，修改后将回到草稿',
  },
  published: {
    label: '已发布',
    tone: 'published',
    scope: '用于后续岗位抽取与领域归类',
  },
  archived: {
    label: '已归档',
    tone: 'archived',
    scope: '不再用于新任务，仅保留历史引用',
  },
}

export const occupationFieldStatusOrder: OccupationFieldStatus[] = [
  'draft',
  'needs_review',
  'approved',
  'rejected',
  'published',
  'archived',
]

export function getOccupationFieldStatusMeta(
  status: string,
): OccupationFieldStatusMeta {
  if (
    Object.prototype.hasOwnProperty.call(
      occupationFieldStatusMeta,
      status,
    )
  ) {
    return occupationFieldStatusMeta[
      status as OccupationFieldStatus
    ]
  }

  return {
    label: status,
    tone: 'unknown',
    scope: '未识别的契约状态，请联系后端确认',
  }
}
