import type { OccupationFieldLifecycleStatus } from './api'
import type { LanguagePreference } from '../settings/settingsPreferences'

export type OccupationFieldStatusTone =
  | OccupationFieldLifecycleStatus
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
  archived: {
    order: 0,
    label: '已归档',
    tone: 'archived',
    scope: '不再用于新任务，仅保留历史引用',
  },
  published: {
    order: 1,
    label: '已发布',
    tone: 'published',
    scope: '用于后续岗位抽取与领域归类',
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
  language: LanguagePreference = 'zh-CN',
): OccupationFieldStatusMeta {
  const english = language === 'en-US'
  if (
    Object.prototype.hasOwnProperty.call(
      occupationFieldStatusDefinitions,
      status,
    )
  ) {
    const { label, tone, scope } = occupationFieldStatusDefinitions[
      status as OccupationFieldLifecycleStatus
    ]

    if (english) {
      return status === 'archived'
        ? { label: 'Archived', tone, scope: 'Retained for historical references and excluded from new tasks' }
        : { label: 'Published', tone, scope: 'Used for future job extraction and field classification' }
    }
    return { label, tone, scope }
  }

  const normalizedStatus = status.trim()

  return {
    label: english ? 'Unknown status' : '未知状态',
    tone: 'unknown',
    scope: normalizedStatus
      ? english ? 'The current status is not recognized' : '当前状态暂无法识别'
      : english ? 'No status information' : '暂无状态信息',
  }
}

export function sortFieldsByLifecycle<
  T extends { status: string; code: string },
>(items: readonly T[]): T[] {
  return [...items].sort((left, right) => {
    const archiveOrder =
      Number(left.status === 'archived') -
      Number(right.status === 'archived')

    if (archiveOrder !== 0) {
      return archiveOrder
    }

    return left.code.localeCompare(right.code)
  })
}
