import { useCallback, useEffect, useRef, useState } from 'react'

import {
  getCompleteGraphSnapshotExport,
  getGraphSnapshotExport,
} from './api'
import {
  readRecentSnapshotId,
  rememberRecentSnapshotId,
} from './graphPreferences'
import type { GraphSnapshotExport } from './types'

export type SnapshotExportState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'success'; data: GraphSnapshotExport }
  | { status: 'error'; error: unknown }

export function resolveTargetSnapshotId(
  isSnapshotView: boolean,
  snapshotId: string | undefined,
  workspaceId: string,
  autoRestore: boolean,
): string {
  if (!isSnapshotView) return ''
  if (snapshotId) return snapshotId
  return autoRestore ? readRecentSnapshotId(workspaceId) : ''
}

export function useSnapshotExport({
  autoRestoreSnapshot,
  isSnapshotView,
  snapshotId,
  workspaceId,
}: {
  autoRestoreSnapshot: boolean
  isSnapshotView: boolean
  snapshotId?: string | undefined
  workspaceId: string
}) {
  const targetSnapshotId = resolveTargetSnapshotId(
    isSnapshotView,
    snapshotId,
    workspaceId,
    autoRestoreSnapshot,
  )
  const [state, setState] = useState<SnapshotExportState>(() => (
    targetSnapshotId ? { status: 'loading' } : { status: 'idle' }
  ))
  const [request, setRequest] = useState(targetSnapshotId)
  const [attempt, setAttempt] = useState(0)
  const controllerRef = useRef<AbortController | null>(null)

  if (request !== targetSnapshotId) {
    setRequest(targetSnapshotId)
    setState(targetSnapshotId ? { status: 'loading' } : { status: 'idle' })
  }

  useEffect(() => {
    if (!targetSnapshotId) return
    const controller = new AbortController()
    controllerRef.current?.abort()
    controllerRef.current = controller
    void getCompleteGraphSnapshotExport(
      targetSnapshotId,
      controller.signal,
      getGraphSnapshotExport,
    )
      .then((data) => {
        if (controller.signal.aborted) return
        rememberRecentSnapshotId(workspaceId, data.snapshot_id)
        setState({ status: 'success', data })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setState({ status: 'error', error })
      })
    return () => controller.abort()
  }, [attempt, targetSnapshotId, workspaceId])

  useEffect(() => () => controllerRef.current?.abort(), [])

  const retry = useCallback(() => {
    setState({ status: 'loading' })
    setAttempt((current) => current + 1)
  }, [])

  return { retry, state, targetSnapshotId }
}
