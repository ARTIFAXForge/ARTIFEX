import { useEffect, useRef, useState } from 'react'
import { Building2, Check, LoaderCircle, Plus, X } from 'lucide-react'

import type { WorkspaceAccessItem } from '../../auth/api'
import { CreateWorkspaceDrawer } from '../../organizations/CreateWorkspaceDrawer'
import { agentWorkspaceRoleLabel, useAgentWorkbenchLanguage } from '../i18n'
import './workspaceDialog.css'

type WorkspaceDialogMode = 'pick' | 'create'

export type WorkspaceDialogProps = {
  workspaces: WorkspaceAccessItem[]
  currentWorkspaceId: string | null
  switchingWorkspaceId: string | null
  onSwitchWorkspace: (workspaceId: string) => Promise<void>
  onWorkspacesChanged: () => Promise<void>
  onClose: () => void
}

export function WorkspaceDialog({
  workspaces,
  currentWorkspaceId,
  switchingWorkspaceId,
  onSwitchWorkspace,
  onWorkspacesChanged,
  onClose,
}: WorkspaceDialogProps) {
  const { language, text } = useAgentWorkbenchLanguage()
  const dialog = useRef<HTMLDivElement | null>(null)
  const [mode, setMode] = useState<WorkspaceDialogMode>('pick')
  const [error, setError] = useState<string | null>(null)
  const currentWorkspace = workspaces.find(
    (workspace) => workspace.workspace_id === currentWorkspaceId,
  )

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

  if (mode === 'create' && currentWorkspace !== undefined) {
    return (
      <CreateWorkspaceDrawer
        organizationId={currentWorkspace.organization_id}
        organizationName={currentWorkspace.organization_name}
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
            <h2>{text('切换工作区', 'Switch workspace')}</h2>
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
          {currentWorkspace !== undefined && (
              <button
                type="button"
                className="dsh-workspace-dialog__create"
                onClick={() => {
                  setMode('create')
                  setError(null)
                }}
              >
                <Plus size={15} />
                {text('创建新工作区', 'Create workspace')}
              </button>
            )}
        </div>
      </div>
    </div>
  )
}
