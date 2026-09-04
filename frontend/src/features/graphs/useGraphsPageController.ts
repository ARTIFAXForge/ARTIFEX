import { useState } from 'react'

import { resolveNodeIdentifier, type GraphViewNode } from '../../components/graph/model'
import {
  getSnapshotDownloadFileName,
  serializeSnapshotExport,
} from './graphRequests'
import { rememberRecentSnapshotId } from './graphPreferences'
import { useGraphPanelController } from './useGraphPanelController'
import { useJobDirect } from './useJobDirect'
import { useSnapshotExport } from './useSnapshotExport'
import type { GraphExplorerQueryKind } from './graphExplorerLogic'
import type { GraphSnapshotBuildResult, GraphSnapshotExport } from './types'
import type { GraphsPageProps } from './GraphsPage'

function downloadSnapshot(snapshot: GraphSnapshotExport) {
  const blob = new Blob([serializeSnapshotExport(snapshot)], {
    type: 'application/json;charset=utf-8',
  })
  const downloadUrl = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = downloadUrl
  anchor.download = getSnapshotDownloadFileName(snapshot.snapshot_id)
  document.body.append(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(downloadUrl), 1_000)
}

type GraphsPageControllerProps = Omit<
  GraphsPageProps,
  'autoRestoreSnapshot' | 'canRebuild' | 'showBreadcrumb' | 'workspaceId'
> & {
  autoRestoreSnapshot: boolean
  canRebuild: boolean
  showBreadcrumb: boolean
  workspaceId: string
}

export function useGraphsPageController(props: GraphsPageControllerProps) {
  // A snapshot is the data source; field/job/skill are only lenses into it.
  // Never fall back to a live lens endpoint while a snapshot id is present.
  const isSnapshotView = Boolean(props.snapshotId)
    || (!props.graphField && !props.graphJobId && !props.graphSkillId)
  const [isCreateSnapshotOpen, setIsCreateSnapshotOpen] = useState(false)
  const snapshot = useSnapshotExport({
    autoRestoreSnapshot: props.autoRestoreSnapshot,
    isSnapshotView,
    snapshotId: props.snapshotId,
    workspaceId: props.workspaceId,
  })
  const isCanvasStageAvailable = isSnapshotView && snapshot.state.status === 'success'
  const panel = useGraphPanelController(snapshot.targetSnapshotId, isCanvasStageAvailable)
  const jobDirect = useJobDirect(props.onOpenJob)

  function handleAdvancedGraphQuery(kind: GraphExplorerQueryKind, identifier: string) {
    const normalizedIdentifier = identifier.trim()
    if (!normalizedIdentifier) return
    if (kind === 'field') props.onOpenField?.(normalizedIdentifier)
    else props.onOpenJob?.(normalizedIdentifier)
  }
  function handleSnapshotCreated(data: GraphSnapshotBuildResult) {
    setIsCreateSnapshotOpen(false)
    rememberRecentSnapshotId(props.workspaceId, data.snapshot_id)
    props.onOpenSnapshot?.(data.snapshot_id)
  }
  function handleCanvasDrillDown(node: GraphViewNode): boolean {
    const identifier = resolveNodeIdentifier(node)
    if (!identifier) return false
    if (node.kind === 'Field' && props.onOpenField) {
      props.onOpenField(identifier)
      return true
    }
    if (node.kind === 'Job' && props.onOpenJob) {
      props.onOpenJob(identifier)
      return true
    }
    if (node.kind === 'Skill' && props.onOpenSkill) {
      props.onOpenSkill(identifier)
      return true
    }
    return false
  }

  return {
    downloadSnapshot,
    handleAdvancedGraphQuery,
    handleCanvasDrillDown,
    handleSnapshotCreated,
    isCreateSnapshotOpen,
    isSnapshotView,
    jobDirect,
    panel,
    props,
    setIsCreateSnapshotOpen,
    snapshot,
  }
}

export type GraphsPageController = ReturnType<typeof useGraphsPageController>
