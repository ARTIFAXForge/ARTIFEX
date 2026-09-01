import { useRef, useState, type FormEvent } from 'react'
import { CheckCircle2, LoaderCircle } from 'lucide-react'

import { ResourceModal } from '../../components/workspace/ResourceWorkspace.tsx'
import { useLanguagePreference } from '../settings/useLanguagePreference.ts'
import { createWorkspace } from './api.ts'
import type { WorkspaceDetail } from './types.ts'
import {
  createWorkspaceIdempotencyKey,
  describeWorkspaceCreationError,
  validateWorkspaceName,
} from './workspaceCreation.ts'
import './OrganizationWorkspaces.css'

type CreationAttempt = {
  normalizedName: string
  idempotencyKey: string
}

export type CreateWorkspaceDrawerProps = {
  organizationId: string
  organizationName: string
  onClose: () => void
  onEnterWorkspace: (workspaceId: string) => Promise<void>
  /** Omit when there is no current Workspace to stay in. */
  onStayCurrent?: () => void | Promise<void>
}

export function CreateWorkspaceDrawer({
  organizationId,
  organizationName,
  onClose,
  onEnterWorkspace,
  onStayCurrent,
}: CreateWorkspaceDrawerProps) {
  const english = useLanguagePreference() === 'en-US'
  const attemptRef = useRef<CreationAttempt | null>(null)
  const [name, setName] = useState('')
  const [fieldError, setFieldError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [safeToRetry, setSafeToRetry] = useState(false)
  const [pending, setPending] = useState<'create' | 'enter' | 'stay' | null>(null)
  const [created, setCreated] = useState<WorkspaceDetail | null>(null)

  async function submitCreation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return

    const validated = validateWorkspaceName(name)
    if (!validated.ok) {
      setFieldError(
        validated.reason === 'required'
          ? (english ? 'Enter a workspace name.' : '请输入工作区名称。')
          : (english
              ? 'Workspace names can contain at most 200 characters.'
              : '工作区名称不能超过 200 个字符。'),
      )
      return
    }

    const previousAttempt = attemptRef.current
    const idempotencyKey =
      previousAttempt?.normalizedName === validated.value.name
        ? previousAttempt.idempotencyKey
        : createWorkspaceIdempotencyKey()
    attemptRef.current = {
      normalizedName: validated.value.name,
      idempotencyKey,
    }

    setPending('create')
    setActionError(null)
    setSafeToRetry(false)
    try {
      const workspace = await createWorkspace(
        organizationId,
        validated.value,
        { idempotencyKey },
      )
      attemptRef.current = null
      setCreated(workspace)
    } catch (error) {
      const described = describeWorkspaceCreationError(error, english)
      setActionError(described.message)
      setSafeToRetry(described.safeToRetry)
    } finally {
      setPending(null)
    }
  }

  async function enterWorkspace() {
    if (!created || pending) return
    setPending('enter')
    setActionError(null)
    try {
      await onEnterWorkspace(created.workspace_id)
      onClose()
    } catch {
      setActionError(
        english
          ? 'The workspace was created, but switching failed. Retry entering it; do not create it again.'
          : '工作区已经创建，但切换失败。请重试进入，不要再次创建。',
      )
      setPending(null)
    }
  }

  async function stayCurrent() {
    if (pending) return
    setPending('stay')
    setActionError(null)
    try {
      await onStayCurrent?.()
      onClose()
    } catch {
      setActionError(
        english
          ? 'The workspace was created, but the workspace list could not be refreshed.'
          : '工作区已经创建，但工作区列表刷新失败。',
      )
      setPending(null)
    }
  }

  function closeDrawer() {
    if (pending) return
    if (!created) {
      onClose()
      return
    }
    if (onStayCurrent) {
      void stayCurrent()
    } else {
      void enterWorkspace()
    }
  }

  if (created) {
    return (
      <ResourceModal
        eyebrow={english ? 'Workspace ready' : 'Workspace 已就绪'}
        title={english ? `“${created.name}” was created` : `工作区「${created.name}」已创建`}
        description={english
          ? 'The published occupation-field catalog has been initialized. Creating the workspace again is not necessary.'
          : '已发布的岗位领域目录已经初始化，无需再次创建。'}
        onClose={closeDrawer}
      >
        <div className="organization-workspace-create__success">
          <CheckCircle2 size={30} aria-hidden="true" />
          <p>
            {english
              ? `You now own this workspace in ${organizationName}.`
              : `你现在是「${organizationName}」中该工作区的所有者。`}
          </p>
        </div>
        {actionError && (
          <p className="organization-workspace-form__error" role="alert">
            {actionError}
          </p>
        )}
        <footer className="organization-workspace-form__actions">
          {onStayCurrent && (
            <button type="button" disabled={pending !== null} onClick={() => void stayCurrent()}>
              {pending === 'stay'
                ? (english ? 'Refreshing…' : '正在刷新…')
                : (english ? 'Stay in current workspace' : '留在当前工作区')}
            </button>
          )}
          <button
            className="rw-button rw-button--primary"
            type="button"
            disabled={pending !== null}
            onClick={() => void enterWorkspace()}
          >
            {pending === 'enter'
              ? (english ? 'Entering…' : '正在进入…')
              : (english ? 'Enter new workspace' : '进入新工作区')}
          </button>
        </footer>
      </ResourceModal>
    )
  }

  return (
    <ResourceModal
      eyebrow={english ? 'Organization workspace' : 'Organization 工作区'}
      title={english ? 'New workspace' : '新建工作区'}
      description={english
        ? `Create an isolated workspace in ${organizationName}. You will own it, and its occupation-field catalog will be initialized automatically.`
        : `在「${organizationName}」中创建独立工作区。你会成为所有者，岗位领域目录将自动初始化。`}
      onClose={closeDrawer}
    >
      <form
        className="organization-workspace-form"
        onSubmit={(event) => void submitCreation(event)}
        noValidate
      >
        <label>
          <span>{english ? 'Workspace name' : '工作区名称'}</span>
          <input
            value={name}
            maxLength={200}
            autoFocus
            disabled={pending !== null}
            aria-label={english ? 'Workspace name' : '工作区名称'}
            placeholder={english ? 'For example: Campus Recruiting' : '例如：校园招聘'}
            aria-invalid={Boolean(fieldError)}
            onChange={(event) => {
              setName(event.target.value)
              setFieldError(null)
              setActionError(null)
              setSafeToRetry(false)
            }}
          />
          <small>
            {english
              ? '1–200 characters. Leading and trailing spaces are removed.'
              : '1–200 个字符，提交前会自动移除首尾空格。'}
          </small>
          {fieldError && <small role="alert">{fieldError}</small>}
        </label>
        {actionError && (
          <p className="organization-workspace-form__error" role="alert">
            {actionError}
          </p>
        )}
        <footer className="organization-workspace-form__actions">
          <button type="button" onClick={closeDrawer} disabled={pending !== null}>
            {english ? 'Cancel' : '取消'}
          </button>
          <button
            className="rw-button rw-button--primary"
            type="submit"
            disabled={pending !== null}
          >
            {pending === 'create' && <LoaderCircle className="organization-workspace-spinner" size={16} aria-hidden="true" />}
            {pending === 'create'
              ? (english ? 'Creating…' : '创建中…')
              : safeToRetry
                ? (english ? 'Safely retry creation' : '安全重试本次创建')
                : (english ? 'Create workspace' : '创建工作区')}
          </button>
        </footer>
      </form>
    </ResourceModal>
  )
}
