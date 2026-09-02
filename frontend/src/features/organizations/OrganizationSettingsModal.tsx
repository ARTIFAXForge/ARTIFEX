import { useId, useState, type FormEvent } from 'react'
import { ShieldCheck, Trash2, TriangleAlert } from 'lucide-react'

import { ApiRequestError } from '../../api/client.ts'
import { ResourceModal } from '../../components/workspace/ResourceWorkspace.tsx'
import { useLanguagePreference } from '../settings/useLanguagePreference.ts'
import { deleteOrganization, updateOrganization } from './api.ts'
import type { OrganizationRole, OrganizationSummary } from './types.ts'
import './OrganizationWorkspaces.css'

const organizationRoleLabels: Record<OrganizationRole, [string, string]> = {
  owner: ['组织所有者', 'Organization owner'],
  admin: ['组织管理员', 'Organization administrator'],
  member: ['组织成员', 'Organization member'],
}

export type OrganizationSettingsModalProps = {
  organization: OrganizationSummary
  onClose: () => void
  onOrganizationChanged: (
    organization: OrganizationSummary | null,
  ) => void | Promise<void>
}

function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiRequestError && error.message.trim()) return error.message
  if (error instanceof Error && error.message.trim()) return error.message
  return fallback
}

export function OrganizationSettingsModal({
  organization,
  onClose,
  onOrganizationChanged,
}: OrganizationSettingsModalProps) {
  const english = useLanguagePreference() === 'en-US'
  const nameId = useId()
  const confirmationId = useId()
  const [current, setCurrent] = useState(organization)
  const [name, setName] = useState(organization.name)
  const [pending, setPending] = useState<'rename' | 'delete' | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const [confirmingDelete, setConfirmingDelete] = useState(false)
  const [confirmation, setConfirmation] = useState('')

  const canManage = current.role === 'owner' || current.role === 'admin'
  const canDelete = current.role === 'owner'
  const normalizedName = name.trim()
  const renameDisabled =
    pending !== null ||
    !canManage ||
    !normalizedName ||
    normalizedName.length > 200 ||
    normalizedName === current.name

  async function renameOrganization(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (renameDisabled) return
    setPending('rename')
    setError(null)
    setSaved(false)
    try {
      const updated = await updateOrganization(current.organization_id, {
        name: normalizedName,
      })
      setCurrent(updated)
      setName(updated.name)
      setSaved(true)
      await onOrganizationChanged(updated)
    } catch (requestError: unknown) {
      setError(errorMessage(
        requestError,
        english ? 'Could not rename the Organization.' : '无法重命名组织。',
      ))
    } finally {
      setPending(null)
    }
  }

  async function removeOrganization(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (
      !canDelete ||
      pending !== null ||
      confirmation !== current.name ||
      current.workspaces.length > 0
    ) return

    setPending('delete')
    setError(null)
    try {
      await deleteOrganization(current.organization_id, {
        confirmation_name: confirmation,
      })
      await onOrganizationChanged(null)
      onClose()
    } catch (requestError: unknown) {
      if (requestError instanceof ApiRequestError && requestError.status === 409) {
        setError(english
          ? 'This Organization still has an active workspace, possibly one that is not visible in your accessible list. Delete every active workspace first.'
          : '这个组织仍有活跃工作区，其中可能包含未出现在你的可访问列表中的工作区。请先删除全部活跃工作区。')
      } else {
        setError(errorMessage(
          requestError,
          english ? 'Could not delete the Organization.' : '无法删除组织。',
        ))
      }
    } finally {
      setPending(null)
    }
  }

  const roleLabel = organizationRoleLabels[current.role]

  return (
    <ResourceModal
      eyebrow={english ? 'Organization settings' : '组织设置'}
      title={current.name}
      description={english
        ? 'Manage the Organization boundary. Workspace settings remain separate.'
        : '管理组织治理边界；工作区设置保持独立。'}
      onClose={onClose}
      className="organization-settings-modal"
    >
      <div className="organization-settings__identity">
        <ShieldCheck size={19} aria-hidden="true" />
        <div>
          <strong>{english ? roleLabel[1] : roleLabel[0]}</strong>
          <span>
            {english
              ? `${current.workspaces.length} accessible workspace${current.workspaces.length === 1 ? '' : 's'}`
              : `${current.workspaces.length} 个可访问工作区`}
          </span>
        </div>
      </div>

      {error && <p className="organization-workspace-form__error" role="alert">{error}</p>}
      {saved && <p className="organization-settings__saved" role="status">{english ? 'Organization name saved.' : '组织名称已保存。'}</p>}

      <form className="organization-workspace-form" onSubmit={(event) => void renameOrganization(event)} noValidate>
        <label htmlFor={nameId}>
          <span>{english ? 'Organization name' : '组织名称'}</span>
          <input
            id={nameId}
            value={name}
            maxLength={200}
            readOnly={!canManage}
            disabled={pending !== null}
            onChange={(event) => {
              setName(event.target.value)
              setError(null)
              setSaved(false)
            }}
          />
          <small>
            {canManage
              ? (english ? 'Owners and administrators can rename the Organization.' : '组织所有者和管理员可以修改名称。')
              : (english ? 'Your role has read-only access to these settings.' : '你的角色只能查看这些设置。')}
          </small>
        </label>
        {canManage && (
          <footer className="organization-workspace-form__actions">
            <button className="rw-button rw-button--primary" type="submit" disabled={renameDisabled}>
              {pending === 'rename' ? (english ? 'Saving…' : '保存中…') : (english ? 'Save name' : '保存名称')}
            </button>
          </footer>
        )}
      </form>

      {canDelete && (
        <section className="organization-settings__danger" aria-labelledby={`${confirmationId}-danger-title`}>
          <div>
            <TriangleAlert size={18} aria-hidden="true" />
            <span>
              <strong id={`${confirmationId}-danger-title`}>{english ? 'Danger zone' : '危险操作'}</strong>
              <small>
                {english
                  ? 'Only an owner can delete an Organization, and only after every active workspace has been deleted.'
                  : '只有所有者能删除组织，且必须先删除全部活跃工作区。'}
              </small>
            </span>
          </div>

          {!confirmingDelete ? (
            <button
              className="rw-button rw-button--danger"
              type="button"
              disabled={current.workspaces.length > 0 || pending !== null}
              onClick={() => {
                setConfirmingDelete(true)
                setError(null)
              }}
            >
              <Trash2 size={15} aria-hidden="true" />
              {current.workspaces.length > 0
                ? (english ? 'Delete visible workspaces first' : '请先删除可见工作区')
                : (english ? 'Delete Organization' : '删除组织')}
            </button>
          ) : (
            <form className="organization-settings__delete-form" onSubmit={(event) => void removeOrganization(event)}>
              <label htmlFor={confirmationId}>
                <span>
                  {english
                    ? `Enter “${current.name}” to confirm`
                    : `请输入「${current.name}」以确认`}
                </span>
                <input
                  id={confirmationId}
                  value={confirmation}
                  autoComplete="off"
                  autoFocus
                  disabled={pending !== null}
                  onChange={(event) => setConfirmation(event.target.value)}
                />
              </label>
              <footer className="organization-workspace-form__actions">
                <button type="button" disabled={pending !== null} onClick={() => {
                  setConfirmingDelete(false)
                  setConfirmation('')
                }}>
                  {english ? 'Cancel' : '取消'}
                </button>
                <button
                  className="rw-button rw-button--danger"
                  type="submit"
                  disabled={pending !== null || confirmation !== current.name}
                >
                  {pending === 'delete' ? (english ? 'Deleting…' : '删除中…') : (english ? 'Permanently delete' : '永久删除')}
                </button>
              </footer>
            </form>
          )}
        </section>
      )}
    </ResourceModal>
  )
}
