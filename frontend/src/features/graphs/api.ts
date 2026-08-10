import { apiRequest } from '../../api/client'
import {
  buildFieldGraphPath,
  buildJobGraphPath,
  buildSnapshotExportPath,
} from './graphRequests'
import type {
  CreateGraphSnapshotInput,
  FieldGraphData,
  GraphSnapshotBuildResult,
  GraphSnapshotExport,
  JobGraphData,
} from './types'

export function getJobGraph(
  jobId: string,
  signal?: AbortSignal,
): Promise<JobGraphData> {
  return apiRequest<JobGraphData>(buildJobGraphPath(jobId), {
    signal,
  })
}

export function getFieldGraph(
  field: string,
  signal?: AbortSignal,
): Promise<FieldGraphData> {
  return apiRequest<FieldGraphData>(buildFieldGraphPath(field), {
    signal,
  })
}

export function createGraphSnapshot(
  input: CreateGraphSnapshotInput,
  signal?: AbortSignal,
): Promise<GraphSnapshotBuildResult> {
  return apiRequest<GraphSnapshotBuildResult>('/graphs/snapshots', {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  })
}

export function getGraphSnapshotExport(
  snapshotId: string,
  signal?: AbortSignal,
): Promise<GraphSnapshotExport> {
  return apiRequest<GraphSnapshotExport>(
    buildSnapshotExportPath(snapshotId),
    { signal },
  )
}

export type {
  CreateGraphSnapshotInput,
  FieldGraphData,
  GraphSnapshotBuildResult,
  GraphSnapshotExport,
  JobGraphData,
} from './types'
