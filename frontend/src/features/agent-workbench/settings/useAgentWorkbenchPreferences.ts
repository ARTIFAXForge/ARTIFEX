import { useCallback, useEffect, useRef, useState } from 'react'
import {
  getAgentWorkbenchPreferences,
  updateAgentWorkbenchPreferences,
} from '../../agent/api'
import type { AgentWorkbenchPreferences } from '../../agent/types'
import {
  readWorkbenchSettings,
  writeWorkbenchSettings,
  type WorkbenchSettings,
} from './workbenchSettings'

type PreferenceSyncState = {
  loaded: boolean
  saving: boolean
  error: string | null
  updatedAt: string | null
}

function serverPreferenceKey(settings: WorkbenchSettings): string {
  return JSON.stringify({
    notifications: settings.notifications,
    context: settings.context,
  })
}

function mergeServerPreferences(
  local: WorkbenchSettings,
  server: AgentWorkbenchPreferences,
): WorkbenchSettings {
  return {
    ...local,
    notifications: {
      desktop: server.notifications.desktop,
      webPush: server.notifications.web_push,
      email: server.notifications.email,
      sound: server.notifications.sound,
      tabBadge: server.notifications.tab_badge,
      waitingInput: server.notifications.waiting_input,
      waitingApproval: server.notifications.waiting_approval,
      completed: server.notifications.completed,
      failed: server.notifications.failed,
    },
    context: {
      historyEnabled: server.context.history_enabled,
      historyRetentionDays: server.context.history_retention_days,
    },
  }
}

export function useAgentWorkbenchPreferences(workspaceStamp: string): {
  settings: WorkbenchSettings
  setSettings: (settings: WorkbenchSettings) => void
  sync: PreferenceSyncState
  refresh: () => void
} {
  const [settings, setSettingsState] = useState<WorkbenchSettings>(() =>
    readWorkbenchSettings(),
  )
  const [sync, setSync] = useState<PreferenceSyncState>({
    loaded: false,
    saving: false,
    error: null,
    updatedAt: null,
  })
  const [refreshToken, setRefreshToken] = useState(0)
  const revisionRef = useRef(0)
  const savedKeyRef = useRef('')
  const hydratedStampRef = useRef<string | null>(null)
  const saveChainRef = useRef<Promise<void>>(Promise.resolve())

  const setSettings = useCallback((next: WorkbenchSettings): void => {
    setSettingsState(next)
    writeWorkbenchSettings(next)
  }, [])

  const refresh = useCallback((): void => {
    setRefreshToken((value) => value + 1)
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    hydratedStampRef.current = null
    setSync((current) => ({ ...current, loaded: false, error: null }))
    void getAgentWorkbenchPreferences(controller.signal)
      .then((server) => {
        const next = mergeServerPreferences(readWorkbenchSettings(), server)
        revisionRef.current = server.revision
        savedKeyRef.current = serverPreferenceKey(next)
        hydratedStampRef.current = workspaceStamp
        setSettingsState(next)
        writeWorkbenchSettings(next)
        setSync({
          loaded: true,
          saving: false,
          error: null,
          updatedAt: server.updated_at,
        })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        hydratedStampRef.current = workspaceStamp
        setSync({
          loaded: true,
          saving: false,
          error: error instanceof Error ? error.message : 'Agent 设置读取失败',
          updatedAt: null,
        })
      })
    return () => controller.abort()
  }, [refreshToken, workspaceStamp])

  useEffect(() => {
    if (!sync.loaded || hydratedStampRef.current !== workspaceStamp) return
    const desiredKey = serverPreferenceKey(settings)
    if (desiredKey === savedKeyRef.current) return
    const desired = settings
    const timer = window.setTimeout(() => {
      saveChainRef.current = saveChainRef.current.then(async () => {
        setSync((current) => ({ ...current, saving: true, error: null }))
        try {
          let server: AgentWorkbenchPreferences
          try {
            server = await updateAgentWorkbenchPreferences({
              expected_revision: revisionRef.current,
              notifications: {
                desktop: desired.notifications.desktop,
                web_push: desired.notifications.webPush,
                email: desired.notifications.email,
                sound: desired.notifications.sound,
                tab_badge: desired.notifications.tabBadge,
                waiting_input: desired.notifications.waitingInput,
                waiting_approval: desired.notifications.waitingApproval,
                completed: desired.notifications.completed,
                failed: desired.notifications.failed,
              },
              context: {
                history_enabled: desired.context.historyEnabled,
                history_retention_days: desired.context.historyRetentionDays,
              },
            })
          } catch {
            const latest = await getAgentWorkbenchPreferences()
            revisionRef.current = latest.revision
            server = await updateAgentWorkbenchPreferences({
              expected_revision: latest.revision,
              notifications: {
                desktop: desired.notifications.desktop,
                web_push: desired.notifications.webPush,
                email: desired.notifications.email,
                sound: desired.notifications.sound,
                tab_badge: desired.notifications.tabBadge,
                waiting_input: desired.notifications.waitingInput,
                waiting_approval: desired.notifications.waitingApproval,
                completed: desired.notifications.completed,
                failed: desired.notifications.failed,
              },
              context: {
                history_enabled: desired.context.historyEnabled,
                history_retention_days: desired.context.historyRetentionDays,
              },
            })
          }
          revisionRef.current = server.revision
          savedKeyRef.current = desiredKey
          setSync({
            loaded: true,
            saving: false,
            error: null,
            updatedAt: server.updated_at,
          })
        } catch (error) {
          setSync((current) => ({
            ...current,
            saving: false,
            error: error instanceof Error ? error.message : 'Agent 设置保存失败',
          }))
        }
      })
    }, 350)
    return () => window.clearTimeout(timer)
  }, [settings, sync.loaded, workspaceStamp])

  return { settings, setSettings, sync, refresh }
}
