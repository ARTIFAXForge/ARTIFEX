export function canEditOccupationField(status: string): boolean {
  return status === 'draft' || status === 'rejected'
}
