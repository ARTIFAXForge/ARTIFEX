import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ApiRequestError } from '../../api/client'
import {
  getAgentConfiguration,
  getAgentSessionConfiguration,
  updateAgentSessionConfiguration,
} from '../agent/api'
import type {
  AgentApprovalPolicy,
  AgentModelOption,
  AgentPermissionMode,
  AgentSessionConfigurationInput,
} from '../agent/types'
import { agentErrorText, pickAgentText, useAgentWorkbenchLanguage, type AgentWorkbenchLanguage } from './i18n'

type ConfigurationSnapshot = {
  stamp: string | null
  revision: number | null
  value: AgentSessionConfigurationInput | null
  availableModels: AgentModelOption[]
  permissionModes: AgentPermissionMode[]
  approvalPolicies: AgentApprovalPolicy[]
  error: string | null
}

function getConfigurationError(
  error: unknown,
  language: AgentWorkbenchLanguage,
): string {
  if (error instanceof ApiRequestError) {
    if (error.code === 'AGENT_CONFIGURATION_REVISION_CONFLICT') {
      return pickAgentText(language, '配置已在其他页面更新，请重新打开设置后再保存。', 'Configuration changed in another page. Reopen settings before saving again.')
    }
    if (error.status === 409) return pickAgentText(language, '配置与服务端状态冲突，请刷新后重试。', 'Configuration conflicts with the service. Refresh and try again.')
    if (error.status === 403) return pickAgentText(language, '当前角色没有修改 Agent 配置的权限。', 'Your role cannot change Agent configuration.')
    return agentErrorText(error.message, language, `Configuration request failed (${error.status}).`) ?? `Configuration request failed (${error.status}).`
  }
  return error instanceof Error ? error.message : pickAgentText(language, 'Agent 配置读取失败', 'Could not load Agent configuration')
}

/**
 * Loads Workspace defaults before a Session exists, then follows the selected
 * Session's durable configuration. Draft defaults are persisted atomically by
 * POST /sessions when the first message is sent.
 */
export function useAgentConfiguration(
  sessionId: string | null,
  workspaceId?: string,
) {
  const { language } = useAgentWorkbenchLanguage()
  const stamp = sessionId ?? `workspace-default:${workspaceId ?? 'api-context'}`
  const activeStampRef = useRef(stamp)
  activeStampRef.current = stamp
  const [snapshot, setSnapshot] = useState<ConfigurationSnapshot>({
    stamp: null,
    revision: null,
    value: null,
    availableModels: [],
    permissionModes: [],
    approvalPolicies: [],
    error: null,
  })
  const [savingStamp, setSavingStamp] = useState<string | null>(null)
  const savingStampRef = useRef<string | null>(null)
  const [reloadToken, setReloadToken] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    const request = sessionId
      ? getAgentSessionConfiguration(sessionId, controller.signal).then((result) => ({
          revision: result.revision,
          value: result.configuration,
          availableModels: result.available_models,
          permissionModes: result.permission_modes,
          approvalPolicies: result.approval_policies,
        }))
      : getAgentConfiguration(controller.signal).then((result) => ({
          revision: null,
          value: result.default_configuration,
          availableModels: result.available_models,
          permissionModes: result.permission_modes,
          approvalPolicies: result.approval_policies,
        }))

    void request
      .then((result) => {
        if (controller.signal.aborted) return
        setSnapshot({ stamp, ...result, error: null })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setSnapshot({
          stamp,
          revision: null,
          value: null,
          availableModels: [],
          permissionModes: [],
          approvalPolicies: [],
          error: getConfigurationError(error, language),
        })
      })
    return () => controller.abort()
  }, [language, reloadToken, sessionId, stamp])

  const current = snapshot.stamp === stamp ? snapshot : null
  const isLoading = current === null
  const isSaving = savingStamp === stamp

  const save = useCallback(async (
    next: AgentSessionConfigurationInput,
  ): Promise<boolean> => {
    if (savingStampRef.current !== null) return false
    const requestStamp = stamp
    savingStampRef.current = requestStamp
    setSavingStamp(requestStamp)
    try {
      if (!sessionId) {
        if (activeStampRef.current === requestStamp) {
          setSnapshot((state) => ({
            ...state,
            stamp: requestStamp,
            value: next,
            error: null,
          }))
        }
        return true
      }
      if (current?.revision === null || current?.revision === undefined) {
        return false
      }
      const result = await updateAgentSessionConfiguration(
        sessionId,
        next,
        current.revision,
      )
      if (activeStampRef.current !== requestStamp) return true
      setSnapshot({
        stamp: requestStamp,
        revision: result.revision,
        value: result.configuration,
        availableModels: result.available_models,
        permissionModes: result.permission_modes,
        approvalPolicies: result.approval_policies,
        error: null,
      })
      return true
    } catch (error) {
      if (
        sessionId
        && error instanceof ApiRequestError
        && error.code === 'AGENT_CONFIGURATION_REVISION_CONFLICT'
      ) {
        try {
          const latest = await getAgentSessionConfiguration(sessionId)
          if (activeStampRef.current === requestStamp) {
            setSnapshot({
              stamp: requestStamp,
              revision: latest.revision,
              value: latest.configuration,
              availableModels: latest.available_models,
              permissionModes: latest.permission_modes,
              approvalPolicies: latest.approval_policies,
              error: getConfigurationError(error, language),
            })
          }
          return false
        } catch {
          // Keep the original revision conflict when the recovery read also fails.
        }
      }
      if (activeStampRef.current === requestStamp) {
        setSnapshot((state) => ({
          ...state,
          stamp: requestStamp,
          error: getConfigurationError(error, language),
        }))
      }
      return false
    } finally {
      if (savingStampRef.current === requestStamp) {
        savingStampRef.current = null
        setSavingStamp((current) => (current === requestStamp ? null : current))
      }
    }
  }, [current?.revision, language, sessionId, stamp])

  const selectModel = useCallback(async (model: string): Promise<boolean> => {
    const base = current?.value
    if (!base || base.model === model) return Boolean(base)
    const option = current.availableModels.find((item) => item.id === model)
    if (!option) return false
    const effort = base.reasoning_effort
    return save({
      ...base,
      model,
      reasoning_effort:
        effort && !option.supported_reasoning_efforts.includes(effort)
          ? null
          : effort,
    })
  }, [current, save])

  const reload = useCallback(() => {
    setReloadToken((value) => value + 1)
  }, [])

  return useMemo(() => ({
    value: current?.value ?? null,
    availableModels: current?.availableModels ?? [],
    permissionModes: current?.permissionModes ?? [],
    approvalPolicies: current?.approvalPolicies ?? [],
    error: current?.error ?? null,
    isLoading,
    isSaving,
    save,
    selectModel,
    reload,
  }), [current, isLoading, isSaving, reload, save, selectModel])
}
