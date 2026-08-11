import type { GraphSnapshotExport } from './types'

function encodeRequiredSegment(
  value: string,
  fieldLabel: string,
): string {
  const normalizedValue = value.trim()

  if (!normalizedValue) {
    throw new Error(`${fieldLabel}不能为空`)
  }

  return encodeURIComponent(normalizedValue)
}

export function buildJobGraphPath(jobId: string): string {
  return `/graphs/jobs/${encodeRequiredSegment(jobId, '岗位 ID')}`
}

export function buildFieldGraphPath(field: string): string {
  return `/graphs/fields/${encodeRequiredSegment(field, '领域代码')}`
}

export function buildSnapshotExportPath(
  snapshotId: string,
): string {
  return (
    '/graphs/snapshots/' +
    `${encodeRequiredSegment(snapshotId, '快照 ID')}/export`
  )
}

export function getSnapshotDownloadFileName(
  snapshotId: string,
): string {
  const safeSnapshotId = snapshotId
    .trim()
    .replace(/[^a-zA-Z0-9_-]+/g, '_')

  return `artifex-graph-snapshot-${safeSnapshotId || 'export'}.json`
}

export function serializeSnapshotExport(
  snapshot: GraphSnapshotExport,
): string {
  return JSON.stringify(snapshot, null, 2)
}
