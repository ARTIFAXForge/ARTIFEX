import type { OccupationFieldStatus } from './api'

export type OccupationFieldStatusTone =
  | 'draft'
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
    scope: '尚未用于新的岗位导入任务',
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
