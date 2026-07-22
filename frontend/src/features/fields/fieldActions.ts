import type { OccupationFieldStatus } from './api'

export function canEditOccupationField(
  status: OccupationFieldStatus,
): boolean {
  return status === 'draft' || status === 'rejected'
}
