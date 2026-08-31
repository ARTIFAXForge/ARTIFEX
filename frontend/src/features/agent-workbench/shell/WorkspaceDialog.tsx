import { useEffect, useRef, useState } from 'react'
import { Building2, Check, LoaderCircle, Plus, X } from 'lucide-react'

import { CreateOrganizationForm } from '../../auth/CreateOrganizationForm'
import type { CreatedOrganization } from '../../auth/accountApi'
import type { WorkspaceAccessItem } from '../../auth/api'
import {
  writeWorkspacePreference,
  type SessionMetadataStorage,
} from '../../auth/authState'
import './workspaceDialog.css'

export type WorkspaceDialogMode = 'pick' | 'create'

export type WorkspaceDialogProps = {
  initialMode: WorkspaceDialogMode
  workspaces: WorkspaceAccessItem[]
  currentWorkspaceId: string | null
  switchingWorkspaceId: string | null
  onSwitchWorkspace: (workspaceId: string) => Promise<void>
  onWorkspacesChanged: () => Promise<void>
  onClose: () => void
}

function getSessionStorage(): SessionMetadataStorage | null {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

export function WorkspaceDialog({
  initialMode,
  workspaces,
  currentWorkspaceId,
  switchingWorkspaceId,
  onSwitchWorkspace,
  onWorkspacesChanged,
  onClose,
}: WorkspaceDialogProps) {
  const dialog = useRef<HTMLDivElement | null>(null)
  const [mode, setMode] = useState<WorkspaceDialogMode>(initialMode)
  const [error, setError] = useState<string | null>(null)
  const [refreshing, setRefreshing] = useState(false)

  useEffect(() => {
    const frame = window.requestAnimationFrame(() => dialog.current?.focus())
    const closeOnEscape = (event: KeyboardEvent): void => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      onClose()
    }
    document.addEventListener('keydown', closeOnEscape)
    return () => {
      window.cancelAnimationFrame(frame)
      document.removeEventListener('keydown', closeOnEscape)
    }
  }, [onClose])

  async function switchWorkspace(workspaceId: string): Promise<void> {
    if (
      refreshing ||
      switchingWorkspaceId !== null ||
      workspaceId === currentWorkspaceId
    ) {
      return
    }
    setError(null)
    try {
      await onSwitchWorkspace(workspaceId)
      onClose()
    } catch {
      setError('无法切换工作区，请稍后重试。')
    }
  }

  async function handleCreated(
    organization: CreatedOrganization,
  ): Promise<void> {
    const workspaceId = organization.workspaces[0]?.workspace_id
    if (!workspaceId) {
      setError('组织已创建，但服务端没有返回可切换的工作区。')
      return
    }

    /*
     * AuthProvider 恢复账号时会读取同一份偏好并验证它确实属于当前用户。
     * 先写偏好、再刷新 /auth/me，可让新建后直接进入新工作区，同时不绕开
     * 原有权限校验，也不复制一套工作区切换状态。
     */
    writeWorkspacePreference(getSessionStorage(), workspaceId)
    setRefreshing(true)
    setError(null)
    try {
      await onWorkspacesChanged()
      onClose()
    } catch {
      setRefreshing(false)
      setError('工作区已创建，但账号权限列表刷新失败，请稍后重新打开。')
    }
  }

  return (
    <div
      className="dsh-workspace-dialog__backdrop"
      onPointerDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div
        ref={dialog}
        className="dsh-workspace-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="工作区"
        aria-busy={refreshing || switchingWorkspaceId !== null || undefined}
        tabIndex={-1}
      >
        <header className="dsh-workspace-dialog__header">
          <div>
            <span>ARTIFEX 工作区</span>
            <h2>{mode === 'pick' ? '切换工作区' : '创建工作区'}</h2>
          </div>
          <button type="button" aria-label="关闭工作区窗口" onClick={onClose}>
            <X size={17} />
          </button>
        </header>

        {error !== null && (
          <p className="dsh-workspace-dialog__error" role="alert">
            {error}
          </p>
        )}

        {mode === 'pick' ? (
          <div className="dsh-workspace-dialog__content">
            <div
              className="dsh-workspace-dialog__list"
              aria-label="可访问工作区"
            >
              {workspaces.map((workspace) => {
                const current = workspace.workspace_id === currentWorkspaceId
                const switching =
                  workspace.workspace_id === switchingWorkspaceId
                return (
                  <button
                    type="button"
                    key={workspace.workspace_id}
                    className={current ? 'is-current' : undefined}
                    aria-pressed={current}
                    disabled={current || switchingWorkspaceId !== null}
                    onClick={() => void switchWorkspace(workspace.workspace_id)}
                  >
                    <span className="dsh-workspace-dialog__icon" aria-hidden="true">
                      {switching ? (
                        <LoaderCircle className="is-spinning" size={17} />
                      ) : current ? (
                        <Check size={17} />
                      ) : (
                        <Building2 size={17} />
                      )}
                    </span>
                    <span className="dsh-workspace-dialog__copy">
                      <strong>{workspace.workspace_name}</strong>
                      <small>{workspace.organization_name}</small>
                    </span>
                    <small className="dsh-workspace-dialog__role">
                      {switching ? '正在切换' : current ? '当前' : workspace.role}
                    </small>
                  </button>
                )
              })}
            </div>
            <button
              type="button"
              className="dsh-workspace-dialog__create"
              onClick={() => {
                setMode('create')
                setError(null)
              }}
            >
              <Plus size={15} />
              创建新组织与工作区
            </button>
          </div>
        ) : (
          <div className="dsh-workspace-dialog__form">
            {refreshing ? (
              <div className="dsh-workspace-dialog__refreshing" role="status">
                <LoaderCircle className="is-spinning" size={20} />
                正在刷新工作区权限…
              </div>
            ) : (
              <CreateOrganizationForm
                onCreated={(organization) => void handleCreated(organization)}
                onCancel={() => {
                  setMode('pick')
                  setError(null)
                }}
              />
            )}
          </div>
        )}
      </div>
    </div>
  )
}
