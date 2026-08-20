import type { OccupationFieldLifecycleStatus } from './api'

export type OccupationFieldStatusTone =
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
  OccupationFieldLifecycleStatus,
  OccupationFieldStatusDefinition
> = {
  published: {
    order: 0,
    label: '已发布',
    tone: 'published',
    scope: '用于后续岗位抽取与领域归类',
  },
  archived: {
    order: 1,
    label: '已归档',
    tone: 'archived',
    scope: '不再用于新任务，仅保留历史引用',
  },
}

export const occupationFieldStatusOrder = (
  Object.keys(occupationFieldStatusDefinitions) as OccupationFieldLifecycleStatus[]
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
      status as OccupationFieldLifecycleStatus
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
      left.status as OccupationFieldLifecycleStatus,
    )
    const rightOrder = occupationFieldStatusOrder.indexOf(
      right.status as OccupationFieldLifecycleStatus,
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
