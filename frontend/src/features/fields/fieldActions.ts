import type { OccupationFieldStatus } from './api'

export type OccupationFieldAction = 'publish' | 'archive'

export function canEditOccupationField(status: string): boolean {
  return status === 'draft' || status === 'published'
}

export function canPublishOccupationField(status: string): boolean {
  return status === 'draft'
}

export function canArchiveOccupationField(status: string): boolean {
  return status === 'published'
}

export function getOccupationFieldActionLabel(
  action: OccupationFieldAction,
): string {
  return action === 'publish' ? '发布领域' : '归档领域'
}

export function getOccupationFieldActionTargetStatus(
  action: OccupationFieldAction,
): OccupationFieldStatus {
  return action === 'publish' ? 'published' : 'archived'
}
