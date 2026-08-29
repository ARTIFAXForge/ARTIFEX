import { useCallback, useEffect, useState } from 'react'

import {
  addRecentSnapshot,
  clampRailWidth,
  forgetRecentSnapshot,
  forgetRecentSnapshotId,
  readGraphPreferences,
  writeGraphPreferences,
  type GraphPreferences,
} from './graphPreferences.ts'

export type GraphPreferencesState = {
  preferences: GraphPreferences
  setRailWidth: (width: number) => void
  setLegendExpanded: (expanded: boolean) => void
  rememberSnapshot: (snapshotId: string) => void
  /** 快照被删掉之后把它从「最近查看」和旧键里一并抹掉。 */
  forgetSnapshot: (snapshotId: string) => void
}

/**
 * 会话态。**只读一次 localStorage**：把它做成受控的 React 状态，之后的写入
 * 是「状态 → 存储」的单向落盘，避免每次渲染都去读存储、也避免两个来源打架。
 *
 * 换工作区时重新读取——面板宽度和最近快照都是按工作区分桶的。
 */
export function useGraphPreferences(workspaceId: string): GraphPreferencesState {
  const [preferences, setPreferences] = useState<GraphPreferences>(
    () => readGraphPreferences(workspaceId),
  )
  const [loadedWorkspaceId, setLoadedWorkspaceId] = useState(workspaceId)

  // 渲染期换桶：放进 effect 会先用上一个工作区的偏好渲染一帧。
  if (loadedWorkspaceId !== workspaceId) {
    setLoadedWorkspaceId(workspaceId)
    setPreferences(readGraphPreferences(workspaceId))
  }

  useEffect(() => {
    writeGraphPreferences(workspaceId, preferences)
  }, [preferences, workspaceId])

  const setRailWidth = useCallback((width: number) => {
    setPreferences((current) => {
      const railWidth = clampRailWidth(width)
      return railWidth === current.railWidth ? current : { ...current, railWidth }
    })
  }, [])

  const setLegendExpanded = useCallback((legendExpanded: boolean) => {
    setPreferences((current) => (
      current.legendExpanded === legendExpanded
        ? current
        : { ...current, legendExpanded }
    ))
  }, [])

  const rememberSnapshot = useCallback((snapshotId: string) => {
    setPreferences((current) => addRecentSnapshot(current, snapshotId))
  }, [])

  /*
   * 这一条要落到存储的**旧键**上，而不是只改 React 状态：`upgradeLegacyGraphRoute`
   * 在下一次冷启动时读的就是旧键，只清内存等于删掉的快照会在刷新后原地复活。
   */
  const forgetSnapshot = useCallback((snapshotId: string) => {
    forgetRecentSnapshotId(workspaceId, snapshotId)
    setPreferences((current) => forgetRecentSnapshot(current, snapshotId))
  }, [workspaceId])

  return {
    preferences,
    setRailWidth,
    setLegendExpanded,
    rememberSnapshot,
    forgetSnapshot,
  }
}
