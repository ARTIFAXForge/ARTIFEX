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

type OccupationFieldStatusDefinition = OccupationFieldStatusMeta & {
  order: number
}

const occupationFieldStatusDefinitions: Record<
  OccupationFieldStatus,
  OccupationFieldStatusDefinition
> = {
  draft: {
    order: 0,
    label: '草稿',
    tone: 'draft',
    scope: '历史草稿状态；当前写入会由服务端直接发布',
  },
  needs_review: {
    order: 1,
    label: '待审核',
    tone: 'needs-review',
    scope: '历史兼容状态；当前流程不再创建审核队列',
  },
  approved: {
    order: 2,
    label: '已通过',
    tone: 'approved',
    scope: '历史兼容状态；当前流程不再等待人工发布',
  },
  rejected: {
    order: 3,
    label: '已驳回',
    tone: 'rejected',
    scope: '历史兼容状态；保存修改后由服务端直接发布',
  },
  published: {
    order: 4,
    label: '已发布',
    tone: 'published',
    scope: '用于后续岗位抽取与领域归类',
  },
  archived: {
    order: 5,
    label: '已归档',
    tone: 'archived',
    scope: '不再用于新任务，仅保留历史引用',
  },
}

export const occupationFieldStatusOrder = (
  Object.keys(occupationFieldStatusDefinitions) as OccupationFieldStatus[]
).sort(
  (left, right) =>
    occupationFieldStatusDefinitions[left].order -
    occupationFieldStatusDefinitions[right].order,
)

export function getOccupationFieldStatusMeta(
  status: string,
): OccupationFieldStatusMeta {
  if (
    Object.prototype.hasOwnProperty.call(
      occupationFieldStatusDefinitions,
      status,
    )
  ) {
    const { label, tone, scope } = occupationFieldStatusDefinitions[
      status as OccupationFieldStatus
    ]

    return { label, tone, scope }
  }

  const normalizedStatus = status.trim()

  return {
    label: normalizedStatus || '未知状态',
    tone: 'unknown',
    scope: '未识别的契约状态，请联系后端确认',
  }
}

export function sortFieldsByLifecycle<
  T extends { status: string; code: string },
>(items: readonly T[]): T[] {
  return [...items].sort((left, right) => {
    const leftOrder = occupationFieldStatusOrder.indexOf(
      left.status as OccupationFieldStatus,
    )
    const rightOrder = occupationFieldStatusOrder.indexOf(
      right.status as OccupationFieldStatus,
    )
    const normalizedLeft =
      leftOrder < 0 ? Number.MAX_SAFE_INTEGER : leftOrder
    const normalizedRight =
      rightOrder < 0 ? Number.MAX_SAFE_INTEGER : rightOrder

    if (normalizedLeft !== normalizedRight) {
      return normalizedLeft - normalizedRight
    }

    return left.code.localeCompare(right.code)
  })
}
