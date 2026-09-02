import { useEffect, useRef, useState } from 'react'
import { Building2, Check, LoaderCircle, Plus, X } from 'lucide-react'

import { CreateOrganizationForm } from '../../auth/CreateOrganizationForm'
import type { CreatedOrganization } from '../../auth/accountApi'
import type { WorkspaceAccessItem } from '../../auth/api'
import { CreateWorkspaceDrawer } from '../../organizations/CreateWorkspaceDrawer'
import { agentWorkspaceRoleLabel, useAgentWorkbenchLanguage } from '../i18n'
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

export function WorkspaceDialog({
  initialMode,
  workspaces,
  currentWorkspaceId,
  switchingWorkspaceId,
  onSwitchWorkspace,
  onWorkspacesChanged,
  onClose,
}: WorkspaceDialogProps) {
  const { language, text } = useAgentWorkbenchLanguage()
  const dialog = useRef<HTMLDivElement | null>(null)
  const [mode, setMode] = useState<WorkspaceDialogMode>(initialMode)
  const [error, setError] = useState<string | null>(null)
  const [createdOrganization, setCreatedOrganization] = useState<CreatedOrganization | null>(null)
  const [creatingFirstWorkspace, setCreatingFirstWorkspace] = useState(false)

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
      setError(text('无法切换工作区，请稍后重试。', 'Could not switch workspaces. Try again.'))
    }
  }

  async function handleCreated(
    organization: CreatedOrganization,
  ): Promise<void> {
    setError(null)
    setCreatedOrganization(organization)
  }

  if (createdOrganization && creatingFirstWorkspace) {
    return (
      <CreateWorkspaceDrawer
        organizationId={createdOrganization.organization_id}
        organizationName={createdOrganization.name}
        onClose={onClose}
        onEnterWorkspace={onSwitchWorkspace}
        onStayCurrent={onWorkspacesChanged}
      />
    )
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
        aria-label={text('工作区', 'Workspace')}
        aria-busy={switchingWorkspaceId !== null || undefined}
        tabIndex={-1}
      >
        <header className="dsh-workspace-dialog__header">
          <div>
            <span>{text('ARTIFEX 工作区', 'ARTIFEX workspace')}</span>
            <h2>{mode === 'pick' ? text('切换工作区', 'Switch workspace') : text('创建 Organization', 'Create organization')}</h2>
          </div>
          <button type="button" aria-label={text('关闭工作区窗口', 'Close workspace window')} onClick={onClose}>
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
              aria-label={text('可访问工作区', 'Available workspaces')}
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
                      {switching
                        ? text('正在切换', 'Switching')
                        : current
                          ? text('当前', 'Current')
                          : agentWorkspaceRoleLabel(workspace.role, language)}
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
              {text('创建新 Organization', 'Create organization')}
            </button>
          </div>
        ) : (
          <div className="dsh-workspace-dialog__form">
            {createdOrganization ? (
              <div className="dsh-workspace-dialog__organization-created">
                <Building2 size={24} aria-hidden="true" />
                <strong>{text(`Organization「${createdOrganization.name}」已创建`, `Organization “${createdOrganization.name}” was created`)}</strong>
                <p>{text('没有自动创建工作区。你可以现在创建首个工作区，也可以稍后处理。', 'No workspace was created automatically. Create the first one now or do it later.')}</p>
                <div>
                  <button type="button" onClick={onClose}>{text('稍后创建', 'Create later')}</button>
                  <button className="is-primary" type="button" onClick={() => setCreatingFirstWorkspace(true)}>
                    {text('创建首个工作区', 'Create first workspace')}
                  </button>
                </div>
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
