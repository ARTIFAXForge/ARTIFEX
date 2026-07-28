import type { DependencyHealthData, DependencyHealthItem } from './api.ts'

export function getDependencyHealthEntries(
  data: DependencyHealthData,
): [string, DependencyHealthItem][] {
  return Object.entries(data.dependencies)
}
