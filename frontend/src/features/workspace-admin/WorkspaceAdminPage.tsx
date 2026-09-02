import { ThemedSelect } from '../../components/forms/ThemedSelect'
import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  Building2,
  KeyRound,
  Link2,
  MailPlus,
  Plus,
  RefreshCw,
  TriangleAlert,
  Users,
} from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import { ResourceDrawer, ResourceEmpty, ResourceFeedback, ResourceModal } from '../../components/workspace/ResourceWorkspace'
import { CreateWorkspaceDrawer } from '../organizations/CreateWorkspaceDrawer'
import { useLanguagePreference } from '../settings/useLanguagePreference'
import {
  changeWorkspaceMemberRole,
  createWorkspaceApiKey,
  createWorkspaceInviteLink,
  deleteWorkspace,
  getOrganizations,
  getWorkspaceApiKeys,
  getWorkspaceInvitations,
  getWorkspaceInviteLinks,
  getWorkspaceMembers,
  inviteWorkspaceMember,
  inviteWorkspaceMembersInBatch,
  removeWorkspaceMember,
  resendWorkspaceInvitation,
  revokeWorkspaceApiKey,
  revokeWorkspaceInvitation,
  revokeWorkspaceInviteLink,
  rotateWorkspaceInviteLink,
  transferWorkspace,
} from './api'
import {
  INVITE_BATCH_MAX_EMAILS,
  apiKeyRoles,
  assignableWorkspaceRoles,
  buildInvitationLink,
  buildInviteLinkUrl,
  canActOnInvitation,
  canManageMember,
  canRotateInviteLink,
  describeApiKeyState,
  describeInviteLinkUsage,
  formatPercentage,
  getWorkspaceRoleLabel,
  invitationStatusLabels,
  inviteLinkRoles,
  inviteLinkStatusLabels,
  isDeleteConfirmationValid,
  sortMembers,
  summariseInvitationFunnel,
  validateApiKeyForm,
  validateBatchInviteForm,
  validateInviteForm,
  validateInviteLinkForm,
} from './workspaceAdminLogic'
import type {
  ApiKeyRole,
  AssignableWorkspaceRole,
  BatchInvitationResult,
  InviteLinkRole,
  OrganizationSummary,
  WorkspaceApiKey,
  WorkspaceApiKeyCreated,
  WorkspaceInvitation,
  WorkspaceInvitationSummary,
  WorkspaceInviteLink,
  WorkspaceInviteLinkCreated,
  WorkspaceMember,
} from './types'
import './WorkspaceAdminPage.css'

type LoadState<T> =
  | { status: 'loading' }
  | { status: 'success'; data: T }
  | { status: 'error'; message: string }

type Dialog =
  | { kind: 'create-workspace' }
  | { kind: 'invite' }
  | { kind: 'batch-invite' }
  | { kind: 'invite-link' }
  | { kind: 'api-key' }
  | { kind: 'remove-member'; member: WorkspaceMember }
  | { kind: 'revoke-invitation'; invitation: WorkspaceInvitationSummary }
  | { kind: 'revoke-invite-link'; inviteLink: WorkspaceInviteLink }
  | { kind: 'revoke-key'; apiKey: WorkspaceApiKey }
  | { kind: 'transfer' }
  | { kind: 'delete' }

function getErrorMessage(error: unknown, english: boolean): string {
  if (error instanceof ApiRequestError) {
    if (error.status === 403) {
      return english
        ? 'Your current role cannot manage this resource. Contact the workspace owner.'
        : '当前角色没有该管理权限，请联系工作区所有者。'
    }
    if (error.status === 404) {
      return english
        ? 'This item no longer exists. Another administrator may have changed it.'
        : '目标对象不存在，可能已被其他管理员处理。'
    }
    if (error.status === 409) {
      return english
        ? `${error.message} (refresh and try again)`
        : `${error.message}（请刷新后重试）`
    }
    return error.message
  }

  if (error instanceof TypeError) {
    return english
      ? 'The workspace service is unavailable. Please try again later.'
      : '工作区服务暂不可用，请稍后重试'
  }

  if (error instanceof Error) return error.message
  return english ? 'An unknown error occurred.' : '发生未知错误'
}

function formatDateTime(value: string | null, english: boolean): string {
  if (!value) return '—'
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(english ? 'en-US' : 'zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function getRoleDisplayLabel(role: string, english: boolean): string {
  if (!english) return getWorkspaceRoleLabel(role)
  return ({
    owner: 'Owner',
    admin: 'Administrator',
    data_manager: 'Data manager',
    reviewer: 'Reviewer',
    analyst: 'Analyst',
    viewer: 'Viewer',
  } as Record<string, string>)[role] ?? role
}

function describeApiKeyStateLocalized(
  apiKey: WorkspaceApiKey,
  english: boolean,
): string {
  const state = describeApiKeyState(apiKey)
  if (!english) return state
  return ({
    已吊销: 'Revoked',
    长期有效: 'No expiry',
    有效期未知: 'Unknown expiry',
    有效: 'Active',
    已过期: 'Expired',
  } as Record<string, string>)[state] ?? state
}

function localizeFormErrors(
  errors: Record<string, string> | null,
  english: boolean,
  nameKind: 'api-key' | 'workspace' = 'api-key',
): Record<string, string> {
  if (!errors || !english) return errors ?? {}
  const messages: Record<string, string> = {
    email: 'Enter a valid invitee email address.',
    emails: `Enter valid email addresses for up to ${INVITE_BATCH_MAX_EMAILS} people.`,
    role: 'Select a role.',
    name: nameKind === 'workspace'
      ? 'Enter a workspace name of no more than 200 characters.'
      : 'Enter a key name of no more than 200 characters.',
    label: 'Enter a purpose label of no more than 200 characters.',
    maxUses: 'Enter an integer from 1 to 1000, or leave this blank.',
    expiresAt: 'Enter a valid expiration time in the future.',
  }
  return Object.fromEntries(
    Object.keys(errors).map((key) => [key, messages[key] ?? errors[key]]),
  )
}

export type WorkspaceAdminPageProps = {
  organizationId: string
  organizationName: string
  workspaceId: string
  workspaceName: string
  /** Mirrors member.manage on the server. */
  canManageMembers: boolean
  /** Mirrors api_key.manage. */
  canManageApiKeys: boolean
  /** Mirrors workspace.transfer (owner only). */
  canTransfer: boolean
  /** Mirrors workspace.delete (owner only). */
  canDelete: boolean
  /** Lets the shell refresh /auth/me after the workspace changes or disappears. */
  onWorkspaceChanged: () => void | Promise<void>
  onSwitchWorkspace?: (workspaceId: string) => Promise<void>
}

export function WorkspaceAdminPage({
  organizationId,
  organizationName,
  workspaceId,
  workspaceName,
  canManageMembers,
  canManageApiKeys,
  canTransfer,
  canDelete,
  onWorkspaceChanged,
  onSwitchWorkspace,
}: WorkspaceAdminPageProps) {
  const language = useLanguagePreference()
  const english = language === 'en-US'
  // A role without the permission never fetches, so it starts settled rather
  // than sitting in a loading state that nothing would ever resolve.
  const [membersState, setMembersState] = useState<LoadState<WorkspaceMember[]>>(
    canManageMembers ? { status: 'loading' } : { status: 'success', data: [] },
  )
  const [invitationsState, setInvitationsState] = useState<
    LoadState<WorkspaceInvitationSummary[]>
  >(canManageMembers ? { status: 'loading' } : { status: 'success', data: [] })
  const [inviteLinksState, setInviteLinksState] = useState<
    LoadState<WorkspaceInviteLink[]>
  >(canManageMembers ? { status: 'loading' } : { status: 'success', data: [] })
  const [keysState, setKeysState] = useState<LoadState<WorkspaceApiKey[]>>(
    canManageApiKeys ? { status: 'loading' } : { status: 'success', data: [] },
  )
  const [organizationsState, setOrganizationsState] = useState<
    LoadState<OrganizationSummary[]>
  >({ status: 'loading' })
  const [version, setVersion] = useState(0)
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [pendingAction, setPendingAction] = useState(false)
  const [issuedInvitation, setIssuedInvitation] =
    useState<WorkspaceInvitation | null>(null)
  // 重发与轮换同样只回一次明文，但发生在表格行上而不是抽屉里，
  // 所以各自需要一块面板级的告示位。
  const [resentInvitation, setResentInvitation] =
    useState<WorkspaceInvitation | null>(null)
  const [issuedInviteLink, setIssuedInviteLink] =
    useState<WorkspaceInviteLinkCreated | null>(null)
  const [issuedApiKey, setIssuedApiKey] =
    useState<WorkspaceApiKeyCreated | null>(null)
  useEffect(() => {
    const controller = new AbortController()

    void getOrganizations(controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return
        setOrganizationsState({ status: 'success', data })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setOrganizationsState({
          status: 'error',
          message: getErrorMessage(error, english),
        })
      })

    return () => controller.abort()
  }, [organizationId, version, english])

  useEffect(() => {
    if (!canManageMembers) return

    const controller = new AbortController()

    void getWorkspaceMembers(workspaceId, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return
        setMembersState({ status: 'success', data: sortMembers(data) })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setMembersState({ status: 'error', message: getErrorMessage(error, english) })
      })

    return () => controller.abort()
  }, [workspaceId, version, canManageMembers, english])

  useEffect(() => {
    if (!canManageMembers) return

    const controller = new AbortController()

    void getWorkspaceInvitations(workspaceId, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return
        setInvitationsState({ status: 'success', data })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setInvitationsState({ status: 'error', message: getErrorMessage(error, english) })
      })

    return () => controller.abort()
  }, [workspaceId, version, canManageMembers, english])

  useEffect(() => {
    if (!canManageMembers) return

    const controller = new AbortController()

    void getWorkspaceInviteLinks(workspaceId, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return
        setInviteLinksState({ status: 'success', data })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setInviteLinksState({ status: 'error', message: getErrorMessage(error, english) })
      })

    return () => controller.abort()
  }, [workspaceId, version, canManageMembers, english])

  useEffect(() => {
    if (!canManageApiKeys) return

    const controller = new AbortController()

    void getWorkspaceApiKeys(workspaceId, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return
        setKeysState({ status: 'success', data })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setKeysState({ status: 'error', message: getErrorMessage(error, english) })
      })

    return () => controller.abort()
  }, [workspaceId, version, canManageApiKeys, english])

  const reload = useCallback(() => {
    setOrganizationsState({ status: 'loading' })
    if (canManageMembers) {
      setMembersState({ status: 'loading' })
      setInvitationsState({ status: 'loading' })
      setInviteLinksState({ status: 'loading' })
    }
    if (canManageApiKeys) setKeysState({ status: 'loading' })
    setVersion((current) => current + 1)
  }, [canManageMembers, canManageApiKeys])

  function closeDialog() {
    setDialog(null)
    setActionError(null)
    setPendingAction(false)
  }

  async function runAction(
    action: () => Promise<void>,
    successMessage: string,
    options: { refreshShell?: boolean } = {},
  ) {
    if (pendingAction) return
    setPendingAction(true)
    setActionError(null)
    try {
      await action()
      setFeedback(successMessage)
      closeDialog()
      if (options.refreshShell) void onWorkspaceChanged()
      reload()
    } catch (error) {
      setActionError(getErrorMessage(error, english))
      setPendingAction(false)
    }
  }

  async function deleteCurrentWorkspace() {
    if (pendingAction) return
    setPendingAction(true)
    setActionError(null)
    try {
      await deleteWorkspace(workspaceId)
      setFeedback(english
        ? `Workspace “${workspaceName}” deleted.`
        : `工作区「${workspaceName}」已删除。`)
      closeDialog()
      await onWorkspaceChanged()
    } catch (error) {
      setActionError(getErrorMessage(error, english))
      setPendingAction(false)
    }
  }

  /**
   * 重发与轮换不弹确认框，但都会换掉明文，所以结果必须当场展示——
   * 走 runAction 的话新链接会随着抽屉一起消失。
   */
  async function resendInvitation(invitation: WorkspaceInvitationSummary) {
    if (pendingAction) return
    setPendingAction(true)
    setFeedback(null)
    try {
      const issued = await resendWorkspaceInvitation(
        workspaceId,
        invitation.invitation_id,
      )
      setResentInvitation(issued)
      reload()
    } catch (error) {
      setInvitationsState({ status: 'error', message: getErrorMessage(error, english) })
    } finally {
      setPendingAction(false)
    }
  }

  async function rotateInviteLink(inviteLink: WorkspaceInviteLink) {
    if (pendingAction) return
    setPendingAction(true)
    setFeedback(null)
    try {
      const rotated = await rotateWorkspaceInviteLink(
        workspaceId,
        inviteLink.invite_link_id,
      )
      setIssuedInviteLink(rotated)
      reload()
    } catch (error) {
      setInviteLinksState({ status: 'error', message: getErrorMessage(error, english) })
    } finally {
      setPendingAction(false)
    }
  }

  const members = membersState.status === 'success' ? membersState.data : []
  const apiKeys = keysState.status === 'success' ? keysState.data : []
  const invitations =
    invitationsState.status === 'success' ? invitationsState.data : []
  const inviteLinks =
    inviteLinksState.status === 'success' ? inviteLinksState.data : []
  const organization = organizationsState.status === 'success'
    ? organizationsState.data.find(
        (candidate) => candidate.organization_id === organizationId,
      ) ?? null
    : null
  const canCreateWorkspace = organization?.can_create_workspace === true
  const organizationDisplayName = organization?.name ?? organizationName
  const funnel = summariseInvitationFunnel(invitations)

  return (
    <section
      className="rw-page"
      aria-label={english ? 'Workspace management' : '工作区管理'}
    >
      {feedback && (
        <ResourceFeedback
          tone="success"
          title={english ? 'Action completed' : '操作已完成'}
          action={
            <button
              className="rw-button rw-button--quiet"
              type="button"
              onClick={() => setFeedback(null)}
            >
              {english ? 'Close' : '关闭'}
            </button>
          }
        >
          {feedback}
        </ResourceFeedback>
      )}

      <section
        className="workspace-admin__panel"
        aria-labelledby="workspace-admin-workspaces"
      >
        <div className="workspace-admin__panel-head">
          <h2 id="workspace-admin-workspaces">
            <Building2 size={16} aria-hidden="true" />
            {english ? 'Workspaces' : '工作区'}
          </h2>
          {canCreateWorkspace && (
            <button
              className="rw-button rw-button--primary"
              type="button"
              onClick={() => {
                setFeedback(null)
                setDialog({ kind: 'create-workspace' })
              }}
            >
              <Plus size={15} aria-hidden="true" />
              {english ? 'New workspace' : '新建工作区'}
            </button>
          )}
        </div>
        {organizationsState.status === 'loading' && (
          <p className="workspace-admin__hint" role="status">
            {english
              ? 'Checking Organization permissions…'
              : '正在检查 Organization 权限……'}
          </p>
        )}
        {organizationsState.status === 'error' && (
          <ResourceFeedback
            tone="error"
            title={english
              ? 'Organization permissions unavailable'
              : 'Organization 权限不可用'}
            action={(
              <button className="rw-button" type="button" onClick={reload}>
                {english ? 'Retry' : '重试'}
              </button>
            )}
          >
            {organizationsState.message}
          </ResourceFeedback>
        )}
        {organizationsState.status === 'success' && canCreateWorkspace && (
          <p className="workspace-admin__hint">
            {english
              ? `Create another isolated workspace in ${organizationDisplayName}. You will become its owner.`
              : `在「${organizationDisplayName}」中创建一个相互隔离的工作区；创建后你会成为所有者。`}
          </p>
        )}
        {organizationsState.status === 'success' && !canCreateWorkspace && (
          <p className="workspace-admin__hint">
            {english
              ? 'Your Organization role does not allow creating workspaces.'
              : '当前 Organization 角色不能创建工作区。'}
          </p>
        )}
      </section>

      {canManageMembers && (
        <section className="workspace-admin__panel" aria-labelledby="workspace-admin-members">
          <div className="workspace-admin__panel-head">
            <h2 id="workspace-admin-members">
              <Users size={16} aria-hidden="true" />
              {english ? 'Members' : '成员'}
            </h2>
            <div className="workspace-admin__row-actions">
              <button className="rw-button" type="button" onClick={reload}>
                <RefreshCw size={15} aria-hidden="true" />
                {english ? 'Refresh' : '刷新'}
              </button>
              <button
                className="rw-button rw-button--primary"
                type="button"
                onClick={() => {
                  setFeedback(null)
                  setIssuedInvitation(null)
                  setDialog({ kind: 'invite' })
                }}
              >
                {english ? 'Invite member' : '邀请成员'}
              </button>
            </div>
          </div>

          {membersState.status === 'loading' && (
            <ResourceFeedback tone="loading">
              {english ? 'Loading members…' : '正在读取成员列表……'}
            </ResourceFeedback>
          )}
          {membersState.status === 'error' && (
            <ResourceFeedback
              tone="error"
              title={english ? 'Members unavailable' : '成员列表不可用'}
            >
              {membersState.message}
            </ResourceFeedback>
          )}
          {membersState.status === 'success' && (
            members.length === 0 ? (
              <ResourceEmpty
                title={english ? 'No members' : '暂无成员'}
                description={english
                  ? 'Invite the first collaborator to this workspace.'
                  : '邀请第一位协作者加入这个工作区。'}
              />
            ) : (
              <div className="workspace-admin__table-scroll">
                <table className="workspace-admin__table">
                  <thead>
                    <tr>
                      <th scope="col">{english ? 'Member' : '成员'}</th>
                      <th scope="col">{english ? 'Role' : '角色'}</th>
                      <th scope="col">{english ? 'Joined' : '加入时间'}</th>
                      <th scope="col"><span className="rw-visually-hidden">{english ? 'Actions' : '操作'}</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {members.map((member) => (
                      <tr key={member.user_id}>
                        <td>
                          <strong>{member.display_name}</strong>
                          <small>{member.email}</small>
                        </td>
                        <td>
                          {canManageMember(member) ? (
                            <ThemedSelect
                              value={member.role}
                              disabled={pendingAction}
                              aria-label={english
                                ? `${member.display_name}'s role`
                                : `${member.display_name} 的角色`}
                              onChange={(event) => {
                                const role = event.target.value as AssignableWorkspaceRole
                                void runAction(
                                  () => changeWorkspaceMemberRole(workspaceId, member.user_id, { role }),
                                  english
                                    ? `${member.display_name}'s role is now ${role}.`
                                    : `${member.display_name} 的角色已改为${getWorkspaceRoleLabel(role)}。`,
                                )
                              }}
                            >
                              {assignableWorkspaceRoles.map((role) => (
                                <option key={role} value={role}>
                                  {getRoleDisplayLabel(role, english)}
                                </option>
                              ))}
                            </ThemedSelect>
                          ) : (
                            <span className="workspace-admin__owner-tag">
                              {getRoleDisplayLabel(member.role, english)}
                            </span>
                          )}
                        </td>
                        <td>{formatDateTime(member.joined_at, english)}</td>
                        <td>
                          {canManageMember(member) && (
                            <button
                              className="rw-button rw-button--quiet"
                              type="button"
                              onClick={() => {
                                setFeedback(null)
                                setDialog({ kind: 'remove-member', member })
                              }}
                            >
                              {english ? 'Remove' : '移除'}
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          )}
        </section>
      )}

      {canManageMembers && (
        <section
          className="workspace-admin__panel"
          aria-labelledby="workspace-admin-invitations"
        >
          <div className="workspace-admin__panel-head">
            <h2 id="workspace-admin-invitations">
              <MailPlus size={16} aria-hidden="true" />
              {english ? 'Invitations' : '邀请'}
            </h2>
            <button
              className="rw-button rw-button--primary"
              type="button"
              onClick={() => {
                setFeedback(null)
                setDialog({ kind: 'batch-invite' })
              }}
            >
              {english ? 'Bulk invite' : '批量邀请'}
            </button>
          </div>

          <dl className="workspace-admin__funnel">
            <div>
              <dt>{english ? 'Sent' : '已发出'}</dt>
              <dd>{funnel.total}</dd>
            </div>
            <div>
              <dt>{english ? 'Pending' : '待接受'}</dt>
              <dd>{funnel.pending}</dd>
            </div>
            <div>
              <dt>{english ? 'Joined' : '已加入'}</dt>
              <dd>{funnel.accepted}</dd>
            </div>
            <div>
              <dt>{english ? 'Expired' : '已过期'}</dt>
              <dd>{funnel.expired}</dd>
            </div>
            <div>
              <dt>{english ? 'Revoked' : '已撤销'}</dt>
              <dd>{funnel.revoked}</dd>
            </div>
            <div>
              <dt>{english ? 'Acceptance' : '接受率'}</dt>
              <dd>{formatPercentage(funnel.acceptanceRate)}</dd>
            </div>
          </dl>

          {resentInvitation && (
            <ResourceFeedback
              tone="notice"
              title={english
                ? 'This new invitation link is shown only once'
                : '新的邀请链接只显示这一次'}
              action={
                <button
                  className="rw-button rw-button--quiet"
                  type="button"
                  onClick={() => setResentInvitation(null)}
                >
                  {english ? 'Saved' : '我已保存'}
                </button>
              }
            >
              <code className="workspace-admin__secret">
                {buildInvitationLink(
                  resentInvitation.token,
                  window.location.origin,
                )}
              </code>
              <span>
                {english
                  ? `The old link for ${resentInvitation.email} is invalid. Share this replacement with them.`
                  : `${resentInvitation.email} 的旧链接已失效，请把这条交给他。`}
              </span>
            </ResourceFeedback>
          )}

          {invitationsState.status === 'loading' && (
            <ResourceFeedback tone="loading">
              {english ? 'Loading invitations…' : '正在读取邀请列表……'}
            </ResourceFeedback>
          )}
          {invitationsState.status === 'error' && (
            <ResourceFeedback
              tone="error"
              title={english ? 'Invitations unavailable' : '邀请列表不可用'}
            >
              {invitationsState.message}
            </ResourceFeedback>
          )}
          {invitationsState.status === 'success' && (
            invitations.length === 0 ? (
              <ResourceEmpty
                title={english ? 'No invitations' : '暂无邀请记录'}
                description={english
                  ? 'Individual and bulk invitations will appear here with their status.'
                  : '逐个邀请或批量邀请后，这里会显示每条邀请的状态与转化。'}
              />
            ) : (
              <div className="workspace-admin__table-scroll">
                <table className="workspace-admin__table">
                  <thead>
                    <tr>
                      <th scope="col">{english ? 'Email' : '受邀邮箱'}</th>
                      <th scope="col">{english ? 'Role' : '角色'}</th>
                      <th scope="col">{english ? 'Status' : '状态'}</th>
                      <th scope="col">{english ? 'Sends' : '发送次数'}</th>
                      <th scope="col">{english ? 'Last sent' : '最近发送'}</th>
                      <th scope="col">{english ? 'Expires' : '过期时间'}</th>
                      <th scope="col"><span className="rw-visually-hidden">{english ? 'Actions' : '操作'}</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {invitations.map((invitation) => (
                      <tr key={invitation.invitation_id}>
                        <td><strong>{invitation.email}</strong></td>
                        <td>{getRoleDisplayLabel(invitation.role, english)}</td>
                        <td>
                          <span
                            className={`workspace-admin__status workspace-admin__status--${invitation.status}`}
                          >
                            {english
                              ? ({ pending: 'Pending', accepted: 'Joined', expired: 'Expired', revoked: 'Revoked' }[invitation.status])
                              : invitationStatusLabels[invitation.status]}
                          </span>
                        </td>
                        <td>{invitation.send_count}</td>
                        <td>{formatDateTime(invitation.last_sent_at, english)}</td>
                        <td>{formatDateTime(invitation.expires_at, english)}</td>
                        <td>
                          {canActOnInvitation(invitation) && (
                            <div className="workspace-admin__row-actions">
                              <button
                                className="rw-button rw-button--quiet"
                                type="button"
                                disabled={pendingAction}
                                onClick={() => {
                                  void resendInvitation(invitation)
                                }}
                              >
                                {english ? 'Resend' : '重发'}
                              </button>
                              {invitation.status !== 'revoked' && (
                                <button
                                  className="rw-button rw-button--quiet"
                                  type="button"
                                  onClick={() => {
                                    setFeedback(null)
                                    setDialog({ kind: 'revoke-invitation', invitation })
                                  }}
                                >
                                  {english ? 'Revoke' : '撤销'}
                                </button>
                              )}
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          )}
        </section>
      )}

      {canManageMembers && (
        <section
          className="workspace-admin__panel"
          aria-labelledby="workspace-admin-invite-links"
        >
          <div className="workspace-admin__panel-head">
            <h2 id="workspace-admin-invite-links">
              <Link2 size={16} aria-hidden="true" />
              {english ? 'Invite links' : '邀请码'}
            </h2>
            <button
              className="rw-button rw-button--primary"
              type="button"
              onClick={() => {
                setFeedback(null)
                setIssuedInviteLink(null)
                setDialog({ kind: 'invite-link' })
              }}
            >
              {english ? 'New invite link' : '新建邀请码'}
            </button>
          </div>

          <p className="workspace-admin__hint">
            {english
              ? 'Share one link with a group and attribute joins by purpose. Invite links cannot grant administrator access.'
              : '一条链接发给一群人，按用途标签归因加入量。邀请码不授予管理员权限，请按可用次数和有效期收口。'}
          </p>

          {issuedInviteLink && (
            <ResourceFeedback
              tone="notice"
              title={english
                ? 'This invite link is shown only once'
                : '邀请链接只显示这一次'}
              action={
                <button
                  className="rw-button rw-button--quiet"
                  type="button"
                  onClick={() => setIssuedInviteLink(null)}
                >
                  {english ? 'Saved' : '我已保存'}
                </button>
              }
            >
              <code className="workspace-admin__secret">
                {buildInviteLinkUrl(
                  issuedInviteLink.code,
                  window.location.origin,
                )}
              </code>
              <span>
                {english
                  ? 'You cannot read it again after closing. Rotate it when you need a new link.'
                  : '关闭后无法再次读取；需要重新分发时用「轮换」换一条新的。'}
              </span>
            </ResourceFeedback>
          )}

          {inviteLinksState.status === 'loading' && (
            <ResourceFeedback tone="loading">
              {english ? 'Loading invite links…' : '正在读取邀请码……'}
            </ResourceFeedback>
          )}
          {inviteLinksState.status === 'error' && (
            <ResourceFeedback
              tone="error"
              title={english ? 'Invite links unavailable' : '邀请码不可用'}
            >
              {inviteLinksState.message}
            </ResourceFeedback>
          )}
          {inviteLinksState.status === 'success' && (
            inviteLinks.length === 0 ? (
              <ResourceEmpty
                title={english ? 'No invite links' : '暂无邀请码'}
                description={english
                  ? 'Create a limited invite link for a recruiting event or internal group.'
                  : '为一次校招宣讲或一个内部群签发一条限次限期的加入链接。'}
              />
            ) : (
              <div className="workspace-admin__table-scroll">
                <table className="workspace-admin__table">
                  <thead>
                    <tr>
                      <th scope="col">{english ? 'Purpose' : '用途'}</th>
                      <th scope="col">{english ? 'Prefix' : '前缀'}</th>
                      <th scope="col">{english ? 'Role' : '角色'}</th>
                      <th scope="col">{english ? 'Status' : '状态'}</th>
                      <th scope="col">{english ? 'Used' : '已用'}</th>
                      <th scope="col">{english ? 'Expires' : '过期时间'}</th>
                      <th scope="col"><span className="rw-visually-hidden">{english ? 'Actions' : '操作'}</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {inviteLinks.map((inviteLink) => (
                      <tr key={inviteLink.invite_link_id}>
                        <td><strong>{inviteLink.label}</strong></td>
                        <td><code>{inviteLink.code_prefix}</code></td>
                        <td>{getRoleDisplayLabel(inviteLink.role, english)}</td>
                        <td>
                          <span
                            className={`workspace-admin__status workspace-admin__status--${inviteLink.status}`}
                          >
                            {english
                              ? ({ active: 'Active', exhausted: 'Limit reached', expired: 'Expired', revoked: 'Revoked' }[inviteLink.status])
                              : inviteLinkStatusLabels[inviteLink.status]}
                          </span>
                        </td>
                        <td>
                          {english
                            ? (inviteLink.max_uses === null
                                ? `${inviteLink.used_count} / unlimited`
                                : `${inviteLink.used_count} / ${inviteLink.max_uses}`)
                            : describeInviteLinkUsage(inviteLink)}
                        </td>
                        <td>{formatDateTime(inviteLink.expires_at, english)}</td>
                        <td>
                          {canRotateInviteLink(inviteLink) && (
                            <div className="workspace-admin__row-actions">
                              <button
                                className="rw-button rw-button--quiet"
                                type="button"
                                disabled={pendingAction}
                                onClick={() => {
                                  void rotateInviteLink(inviteLink)
                                }}
                              >
                                {english ? 'Rotate' : '轮换'}
                              </button>
                              <button
                                className="rw-button rw-button--quiet"
                                type="button"
                                onClick={() => {
                                  setFeedback(null)
                                  setDialog({ kind: 'revoke-invite-link', inviteLink })
                                }}
                              >
                                {english ? 'Revoke' : '吊销'}
                              </button>
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          )}
        </section>
      )}

      {canManageApiKeys && (
        <section className="workspace-admin__panel" aria-labelledby="workspace-admin-keys">
          <div className="workspace-admin__panel-head">
            <h2 id="workspace-admin-keys"><KeyRound size={16} aria-hidden="true" />{english ? 'API keys' : 'API 密钥'}</h2>
            <button
              className="rw-button rw-button--primary"
              type="button"
              onClick={() => {
                setFeedback(null)
                setIssuedApiKey(null)
                setDialog({ kind: 'api-key' })
              }}
            >
              {english ? 'New key' : '新建密钥'}
            </button>
          </div>

          {issuedApiKey && (
            <ResourceFeedback
              tone="notice"
              title={english ? 'This key is shown only once' : '密钥只显示这一次'}
              action={
                <button
                  className="rw-button rw-button--quiet"
                  type="button"
                  onClick={() => setIssuedApiKey(null)}
                >
                  {english ? 'Saved' : '我已保存'}
                </button>
              }
            >
              <code className="workspace-admin__secret">{issuedApiKey.token}</code>
              <span>{english
                ? 'You cannot read it again after closing. Save it somewhere secure now.'
                : '关闭后无法再次读取，请立即保存到安全的位置。'}</span>
            </ResourceFeedback>
          )}

          {keysState.status === 'loading' && (
            <ResourceFeedback tone="loading">{english ? 'Loading API keys…' : '正在读取 API 密钥……'}</ResourceFeedback>
          )}
          {keysState.status === 'error' && (
            <ResourceFeedback tone="error" title={english ? 'API keys unavailable' : 'API 密钥不可用'}>
              {keysState.message}
            </ResourceFeedback>
          )}
          {keysState.status === 'success' && (
            apiKeys.length === 0 ? (
              <ResourceEmpty
                title={english ? 'No API keys' : '暂无 API 密钥'}
                description={english
                  ? 'Issue a restricted key for an automated workflow.'
                  : '为自动化流水线签发一个受限角色的密钥。'}
              />
            ) : (
              <div className="workspace-admin__table-scroll">
                <table className="workspace-admin__table">
                  <thead>
                    <tr>
                      <th scope="col">{english ? 'Name' : '名称'}</th>
                      <th scope="col">{english ? 'Prefix' : '前缀'}</th>
                      <th scope="col">{english ? 'Role' : '角色'}</th>
                      <th scope="col">{english ? 'Status' : '状态'}</th>
                      <th scope="col">{english ? 'Last used' : '最近使用'}</th>
                      <th scope="col"><span className="rw-visually-hidden">{english ? 'Actions' : '操作'}</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {apiKeys.map((apiKey) => (
                      <tr key={apiKey.api_key_id}>
                        <td><strong>{apiKey.name}</strong></td>
                        <td><code>{apiKey.token_prefix}</code></td>
                        <td>{getRoleDisplayLabel(apiKey.role, english)}</td>
                        <td>{describeApiKeyStateLocalized(apiKey, english)}</td>
                        <td>{formatDateTime(apiKey.last_used_at, english)}</td>
                        <td>
                          {!apiKey.revoked_at && (
                            <button
                              className="rw-button rw-button--quiet"
                              type="button"
                              onClick={() => {
                                setFeedback(null)
                                setDialog({ kind: 'revoke-key', apiKey })
                              }}
                            >
                              {english ? 'Revoke' : '吊销'}
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          )}
        </section>
      )}

      {(canTransfer || canDelete) && (
        <section className="workspace-admin__panel workspace-admin__panel--danger" aria-labelledby="workspace-admin-danger">
          <h2 id="workspace-admin-danger">
            <TriangleAlert size={16} aria-hidden="true" />{english ? 'Irreversible actions' : '不可逆操作'}
          </h2>
          <div className="workspace-admin__danger-actions">
            {canTransfer && (
              <div>
                <strong>{english ? 'Transfer ownership' : '移交所有权'}</strong>
                <p>{english
                  ? 'Transfer ownership to another member. Your role will become administrator.'
                  : '把所有者身份转给同一工作区的另一位成员，你会降级为管理员。'}</p>
                <button
                  className="rw-button"
                  type="button"
                  onClick={() => {
                    setFeedback(null)
                    setDialog({ kind: 'transfer' })
                  }}
                >
                  {english ? 'Transfer ownership' : '移交所有权'}
                </button>
              </div>
            )}
            {canDelete && (
              <div>
                <strong>{english ? 'Delete workspace' : '删除工作区'}</strong>
                <p>{english
                  ? 'Data sources, imports, jobs, and graphs will no longer be accessible.'
                  : '删除后其中的数据源、导入、岗位与图谱都不再可访问。'}</p>
                <button
                  className="rw-button rw-button--danger"
                  type="button"
                  onClick={() => {
                    setFeedback(null)
                    setDialog({ kind: 'delete' })
                  }}
                >
                  {english ? 'Delete workspace' : '删除工作区'}
                </button>
              </div>
            )}
          </div>
        </section>
      )}

      {dialog?.kind === 'create-workspace' && (
        <CreateWorkspaceDrawer
          organizationId={organizationId}
          organizationName={organizationDisplayName}
          onClose={closeDialog}
          onEnterWorkspace={async (createdWorkspaceId) => {
            if (!onSwitchWorkspace) {
              throw new Error(english
                ? 'The workspace switcher is unavailable. Refresh the page and enter the new workspace from the switcher.'
                : '工作区切换器暂不可用。请刷新页面后从切换器进入新工作区。')
            }
            await onSwitchWorkspace(createdWorkspaceId)
          }}
          onStayCurrent={onWorkspaceChanged}
        />
      )}

      {dialog?.kind === 'invite' && (
        <InviteMemberDrawer
          english={english}
          issuedInvitation={issuedInvitation}
          pending={pendingAction}
          actionError={actionError}
          onClose={() => {
            setIssuedInvitation(null)
            closeDialog()
          }}
          onSubmit={async (email, role) => {
            const validated = validateInviteForm(email, role)
            if (!validated.ok) return validated.errors
            setPendingAction(true)
            setActionError(null)
            try {
              const invitation = await inviteWorkspaceMember(workspaceId, validated.value)
              setIssuedInvitation(invitation)
              reload()
            } catch (error) {
              setActionError(getErrorMessage(error, english))
            } finally {
              setPendingAction(false)
            }
            return null
          }}
        />
      )}

      {dialog?.kind === 'batch-invite' && (
        <BatchInviteDrawer
          english={english}
          pending={pendingAction}
          actionError={actionError}
          onClose={closeDialog}
          onSubmit={async (raw, role) => {
            const validated = validateBatchInviteForm(raw, role)
            if (!validated.ok) return { errors: validated.errors, result: null }
            setPendingAction(true)
            setActionError(null)
            try {
              const result = await inviteWorkspaceMembersInBatch(
                workspaceId,
                validated.value,
              )
              reload()
              return { errors: null, result }
            } catch (error) {
              setActionError(getErrorMessage(error, english))
              return { errors: null, result: null }
            } finally {
              setPendingAction(false)
            }
          }}
        />
      )}

      {dialog?.kind === 'invite-link' && (
        <CreateInviteLinkDrawer
          english={english}
          pending={pendingAction}
          actionError={actionError}
          onClose={closeDialog}
          onSubmit={async (label, role, maxUses, expiresAt) => {
            const validated = validateInviteLinkForm(
              label,
              role,
              maxUses,
              expiresAt,
            )
            if (!validated.ok) return validated.errors
            setPendingAction(true)
            setActionError(null)
            try {
              const created = await createWorkspaceInviteLink(
                workspaceId,
                validated.value,
              )
              setIssuedInviteLink(created)
              setFeedback(english
                ? `Invite link “${created.label}” created.`
                : `邀请码「${created.label}」已创建。`)
              closeDialog()
              reload()
            } catch (error) {
              setActionError(getErrorMessage(error, english))
              setPendingAction(false)
            }
            return null
          }}
        />
      )}

      {dialog?.kind === 'revoke-invitation' && (
        <ConfirmDrawer
          english={english}
          title={english ? 'Revoke invitation' : '撤销邀请'}
          description={english
            ? `The link sent to ${dialog.invitation.email} will stop working immediately. Use Resend if you only need a replacement.`
            : `${dialog.invitation.email} 手中的链接会立即失效；如果只是想换一条新链接，请改用「重发」。`}
          confirmLabel={english ? 'Revoke invitation' : '确认撤销'}
          pending={pendingAction}
          actionError={actionError}
          onClose={closeDialog}
          onConfirm={() =>
            runAction(
              () =>
                revokeWorkspaceInvitation(
                  workspaceId,
                  dialog.invitation.invitation_id,
                ),
              english
                ? `Invitation for ${dialog.invitation.email} revoked.`
                : `${dialog.invitation.email} 的邀请已撤销。`,
            )
          }
        />
      )}

      {dialog?.kind === 'revoke-invite-link' && (
        <ConfirmDrawer
          english={english}
          title={english ? 'Revoke invite link' : '吊销邀请码'}
          description={english
            ? `“${dialog.inviteLink.label}” will stop working immediately. Revocation cannot be undone.`
            : `「${dialog.inviteLink.label}」会立即失效，已经拿到链接但还没加入的人都会被挡下。吊销不可撤销，之后只能新建。`}
          confirmLabel={english ? 'Revoke link' : '确认吊销'}
          pending={pendingAction}
          actionError={actionError}
          onClose={closeDialog}
          onConfirm={() =>
            runAction(
              () =>
                revokeWorkspaceInviteLink(
                  workspaceId,
                  dialog.inviteLink.invite_link_id,
                ),
              english
                ? `Invite link “${dialog.inviteLink.label}” revoked.`
                : `邀请码「${dialog.inviteLink.label}」已吊销。`,
            )
          }
        />
      )}

      {dialog?.kind === 'api-key' && (
        <CreateApiKeyDrawer
          english={english}
          pending={pendingAction}
          actionError={actionError}
          onClose={closeDialog}
          onSubmit={async (name, role, expiresAt) => {
            const validated = validateApiKeyForm(name, role, expiresAt)
            if (!validated.ok) return validated.errors
            setPendingAction(true)
            setActionError(null)
            try {
              const created = await createWorkspaceApiKey(workspaceId, validated.value)
              setIssuedApiKey(created)
              setFeedback(english
                ? `API key “${created.name}” issued.`
                : `密钥「${created.name}」已签发。`)
              closeDialog()
              reload()
            } catch (error) {
              setActionError(getErrorMessage(error, english))
              setPendingAction(false)
            }
            return null
          }}
        />
      )}

      {dialog?.kind === 'remove-member' && (
        <ConfirmDrawer
          english={english}
          title={english ? 'Remove member' : '移除成员'}
          description={english
            ? `${dialog.member.display_name} (${dialog.member.email}) will lose all access to this workspace.`
            : `${dialog.member.display_name}（${dialog.member.email}）将失去这个工作区的全部访问权限。`}
          confirmLabel={english ? 'Remove member' : '确认移除'}
          pending={pendingAction}
          actionError={actionError}
          onClose={closeDialog}
          onConfirm={() =>
            runAction(
              () => removeWorkspaceMember(workspaceId, dialog.member.user_id),
              english
                ? `${dialog.member.display_name} removed.`
                : `${dialog.member.display_name} 已被移除。`,
            )
          }
        />
      )}

      {dialog?.kind === 'revoke-key' && (
        <ConfirmDrawer
          english={english}
          title={english ? 'Revoke API key' : '吊销 API 密钥'}
          description={english
            ? `API key “${dialog.apiKey.name}” (${dialog.apiKey.token_prefix}) will stop working immediately.`
            : `密钥「${dialog.apiKey.name}」（${dialog.apiKey.token_prefix}）会立即失效，使用它的自动化流程会开始报错。`}
          confirmLabel={english ? 'Revoke key' : '确认吊销'}
          pending={pendingAction}
          actionError={actionError}
          onClose={closeDialog}
          onConfirm={() =>
            runAction(
              () => revokeWorkspaceApiKey(workspaceId, dialog.apiKey.api_key_id),
              english
                ? `API key “${dialog.apiKey.name}” revoked.`
                : `密钥「${dialog.apiKey.name}」已吊销。`,
            )
          }
        />
      )}

      {dialog?.kind === 'transfer' && (
        <TransferOwnershipDrawer
          english={english}
          members={members.filter((member) => canManageMember(member))}
          pending={pendingAction}
          actionError={actionError}
          onClose={closeDialog}
          onSubmit={(targetUserId) =>
            runAction(
              () => transferWorkspace(workspaceId, { target_user_id: targetUserId }),
              english
                ? 'Ownership transferred. Your role is now administrator.'
                : '所有权已移交，你的角色已降级为管理员。',
              { refreshShell: true },
            )
          }
        />
      )}

      {dialog?.kind === 'delete' && (
        <DeleteWorkspaceDrawer
          english={english}
          workspaceName={workspaceName}
          pending={pendingAction}
          actionError={actionError}
          onClose={closeDialog}
          onConfirm={() => void deleteCurrentWorkspace()}
        />
      )}
    </section>
  )
}

type InviteDrawerProps = {
  english: boolean
  issuedInvitation: WorkspaceInvitation | null
  pending: boolean
  actionError: string | null
  onClose: () => void
  onSubmit: (
    email: string,
    role: AssignableWorkspaceRole | '',
  ) => Promise<Record<string, string> | null>
}

function InviteMemberDrawer({
  english,
  issuedInvitation,
  pending,
  actionError,
  onClose,
  onSubmit,
}: InviteDrawerProps) {
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<AssignableWorkspaceRole | ''>('analyst')
  const [errors, setErrors] = useState<Record<string, string>>({})

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    setErrors(localizeFormErrors(await onSubmit(email, role), english))
  }

  if (issuedInvitation) {
    const link = buildInvitationLink(
      issuedInvitation.token,
      window.location.origin,
    )
    return (
      <ResourceDrawer
        eyebrow={english ? 'Workspace members' : '工作区成员'}
        title={english ? 'Invitation issued' : '邀请已签发'}
        description={english
          ? 'Share this link with the invitee through a trusted channel.'
          : '请通过可信渠道把链接交给受邀人。'}
        onClose={onClose}
      >
        <div className="workspace-admin__invitation">
          <dl className="workspace-admin__facts">
            <div><dt>{english ? 'Email' : '受邀邮箱'}</dt><dd>{issuedInvitation.email}</dd></div>
            <div><dt>{english ? 'Role' : '角色'}</dt><dd>{getRoleDisplayLabel(issuedInvitation.role, english)}</dd></div>
            <div><dt>{english ? 'Expires' : '过期时间'}</dt><dd>{formatDateTime(issuedInvitation.expires_at, english)}</dd></div>
          </dl>
          <label>
            <span>{english ? 'One-time acceptance link' : '一次性接受链接'}</span>
            <textarea readOnly rows={3} value={link} />
          </label>
          <p className="workspace-admin__hint">
            {english
              ? 'This link can be used only once. Do not share it publicly.'
              : '链接只能使用一次。请勿通过公开渠道转发。'}
          </p>
          <footer>
            <button className="rw-button rw-button--primary" type="button" onClick={onClose}>
              {english ? 'Done' : '完成'}
            </button>
          </footer>
        </div>
      </ResourceDrawer>
    )
  }

  return (
    <ResourceDrawer
      eyebrow={english ? 'Workspace members' : '工作区成员'}
      title={english ? 'Invite member' : '邀请成员'}
      description={english
        ? 'Issue a one-time acceptance link. Ownership can only be transferred.'
        : '签发一次性接受链接；所有者身份只能通过移交获得。'}
      onClose={onClose}
    >
      <form className="workspace-admin__form" onSubmit={handleSubmit} noValidate>
        <label>
          <span>{english ? 'Invitee email' : '受邀人邮箱'}</span>
          <input
            type="email"
            value={email}
            aria-invalid={Boolean(errors.email)}
            onChange={(event) => setEmail(event.target.value)}
          />
          {errors.email && <small role="alert">{errors.email}</small>}
        </label>
        <label>
          <span>{english ? 'Role' : '角色'}</span>
          <ThemedSelect
            value={role}
            aria-invalid={Boolean(errors.role)}
            onChange={(event) =>
              setRole(event.target.value as AssignableWorkspaceRole | '')
            }
          >
            <option value="">{english ? 'Select a role' : '请选择角色'}</option>
            {assignableWorkspaceRoles.map((item) => (
              <option key={item} value={item}>{getRoleDisplayLabel(item, english)}</option>
            ))}
          </ThemedSelect>
          {errors.role && <small role="alert">{errors.role}</small>}
        </label>
        {actionError && <p className="workspace-admin__form-error" role="alert">{actionError}</p>}
        <footer>
          <button type="button" onClick={onClose} disabled={pending}>{english ? 'Cancel' : '取消'}</button>
          <button className="rw-button rw-button--primary" type="submit" disabled={pending}>
            {pending
              ? (english ? 'Issuing…' : '签发中…')
              : (english ? 'Issue invitation' : '签发邀请')}
          </button>
        </footer>
      </form>
    </ResourceDrawer>
  )
}

type BatchInviteDrawerProps = {
  english: boolean
  pending: boolean
  actionError: string | null
  onClose: () => void
  onSubmit: (
    raw: string,
    role: AssignableWorkspaceRole | '',
  ) => Promise<{
    errors: Record<string, string> | null
    result: BatchInvitationResult | null
  }>
}

function BatchInviteDrawer({
  english,
  pending,
  actionError,
  onClose,
  onSubmit,
}: BatchInviteDrawerProps) {
  const [raw, setRaw] = useState('')
  const [role, setRole] = useState<AssignableWorkspaceRole | ''>('analyst')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [result, setResult] = useState<BatchInvitationResult | null>(null)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    const outcome = await onSubmit(raw, role)
    setErrors(localizeFormErrors(outcome.errors, english))
    if (outcome.result) setResult(outcome.result)
  }

  if (result) {
    return (
      <ResourceDrawer
        eyebrow={english ? 'Workspace members' : '工作区成员'}
        title={english ? 'Bulk invite results' : '批量邀请结果'}
        description={english
          ? 'Each link can be used once. Share each one through a trusted channel.'
          : '每条链接只能使用一次，请分别通过可信渠道交给对应的人。'}
        onClose={onClose}
      >
        <div className="workspace-admin__invitation">
          {result.issued.length > 0 && (
            <label>
              <span>{english ? `${result.issued.length} issued` : `已签发 ${result.issued.length} 条`}</span>
              <textarea
                readOnly
                rows={Math.min(10, result.issued.length + 1)}
                value={result.issued
                  .map(
                    (invitation) =>
                      `${invitation.email}\t${buildInvitationLink(
                        invitation.token,
                        window.location.origin,
                      )}`,
                  )
                  .join('\n')}
              />
            </label>
          )}
          {result.skipped.length > 0 && (
            <div className="workspace-admin__skipped">
              <strong>{english ? `${result.skipped.length} skipped` : `跳过 ${result.skipped.length} 条`}</strong>
              <ul>
                {result.skipped.map((item) => (
                  <li key={item.email}>
                    <code>{item.email}</code>
                    <span>{item.reason}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <p className="workspace-admin__hint">
            {english
              ? 'These links cannot be read again after closing. Use Resend on an invitation when needed.'
              : '关闭后无法再次读取这些链接。需要补发时在邀请列表里对单条使用「重发」。'}
          </p>
          <footer>
            <button
              className="rw-button rw-button--primary"
              type="button"
              onClick={onClose}
            >
              {english ? 'Done' : '完成'}
            </button>
          </footer>
        </div>
      </ResourceDrawer>
    )
  }

  return (
    <ResourceDrawer
      eyebrow={english ? 'Workspace members' : '工作区成员'}
      title={english ? 'Bulk invite' : '批量邀请'}
      description={english
        ? `Invite up to ${INVITE_BATCH_MAX_EMAILS} people at once. Separate emails with lines, commas, semicolons, or spaces.`
        : `一次最多 ${INVITE_BATCH_MAX_EMAILS} 人，粘贴即可：换行、逗号、分号、空格都能分隔。`}
      onClose={onClose}
    >
      <form className="workspace-admin__form" onSubmit={handleSubmit} noValidate>
        <label>
          <span>{english ? 'Invitee emails' : '受邀人邮箱'}</span>
          <textarea
            rows={6}
            value={raw}
            aria-invalid={Boolean(errors.emails)}
            onChange={(event) => setRaw(event.target.value)}
          />
          {errors.emails && <small role="alert">{errors.emails}</small>}
        </label>
        <label>
          <span>{english ? 'Role' : '角色'}</span>
          <ThemedSelect
            value={role}
            aria-invalid={Boolean(errors.role)}
            onChange={(event) =>
              setRole(event.target.value as AssignableWorkspaceRole | '')
            }
          >
            <option value="">{english ? 'Select a role' : '请选择角色'}</option>
            {assignableWorkspaceRoles.map((item) => (
              <option key={item} value={item}>{getRoleDisplayLabel(item, english)}</option>
            ))}
          </ThemedSelect>
          {errors.role && <small role="alert">{errors.role}</small>}
        </label>
        {actionError && <p className="workspace-admin__form-error" role="alert">{actionError}</p>}
        <footer>
          <button type="button" onClick={onClose} disabled={pending}>{english ? 'Cancel' : '取消'}</button>
          <button className="rw-button rw-button--primary" type="submit" disabled={pending}>
            {pending
              ? (english ? 'Issuing…' : '签发中…')
              : (english ? 'Issue invitations' : '批量签发')}
          </button>
        </footer>
      </form>
    </ResourceDrawer>
  )
}

type InviteLinkDrawerProps = {
  english: boolean
  pending: boolean
  actionError: string | null
  onClose: () => void
  onSubmit: (
    label: string,
    role: InviteLinkRole | '',
    maxUses: string,
    expiresAt: string,
  ) => Promise<Record<string, string> | null>
}

function CreateInviteLinkDrawer({
  english,
  pending,
  actionError,
  onClose,
  onSubmit,
}: InviteLinkDrawerProps) {
  const [label, setLabel] = useState('')
  const [role, setRole] = useState<InviteLinkRole | ''>('viewer')
  const [maxUses, setMaxUses] = useState('')
  const [expiresAt, setExpiresAt] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    setErrors(localizeFormErrors(
      await onSubmit(label, role, maxUses, expiresAt),
      english,
    ))
  }

  return (
    <ResourceDrawer
      eyebrow={english ? 'Workspace members' : '工作区成员'}
      title={english ? 'New invite link' : '新建邀请码'}
      description={english
        ? 'Share one link with a group. Invite links cannot grant owner or administrator access.'
        : '一条链接发给一群人。邀请码不授予所有者或管理员权限。'}
      onClose={onClose}
    >
      <form className="workspace-admin__form" onSubmit={handleSubmit} noValidate>
        <label>
          <span>{english ? 'Purpose label' : '用途标签'}</span>
          <input
            value={label}
            maxLength={200}
            placeholder={english ? 'For example: Fall 2026 recruiting event' : '例如：2026 秋招宣讲会'}
            aria-invalid={Boolean(errors.label)}
            onChange={(event) => setLabel(event.target.value)}
          />
          {errors.label && <small role="alert">{errors.label}</small>}
        </label>
        <label>
          <span>{english ? 'Member role' : '加入角色'}</span>
          <ThemedSelect
            value={role}
            aria-invalid={Boolean(errors.role)}
            onChange={(event) => setRole(event.target.value as InviteLinkRole | '')}
          >
            <option value="">{english ? 'Select a role' : '请选择角色'}</option>
            {inviteLinkRoles.map((item) => (
              <option key={item} value={item}>{getRoleDisplayLabel(item, english)}</option>
            ))}
          </ThemedSelect>
          {errors.role && <small role="alert">{errors.role}</small>}
        </label>
        <label>
          <span>{english ? 'Use limit (leave blank for unlimited)' : '可用次数（留空表示不限）'}</span>
          <input
            type="number"
            min={1}
            max={1000}
            value={maxUses}
            aria-invalid={Boolean(errors.maxUses)}
            onChange={(event) => setMaxUses(event.target.value)}
          />
          {errors.maxUses && <small role="alert">{errors.maxUses}</small>}
        </label>
        <label>
          <span>{english ? 'Expiration (leave blank for no expiry)' : '过期时间（留空表示长期有效）'}</span>
          <input
            type="datetime-local"
            value={expiresAt}
            aria-invalid={Boolean(errors.expiresAt)}
            onChange={(event) => setExpiresAt(event.target.value)}
          />
          {errors.expiresAt && <small role="alert">{errors.expiresAt}</small>}
        </label>
        {actionError && <p className="workspace-admin__form-error" role="alert">{actionError}</p>}
        <footer>
          <button type="button" onClick={onClose} disabled={pending}>{english ? 'Cancel' : '取消'}</button>
          <button className="rw-button rw-button--primary" type="submit" disabled={pending}>
            {pending
              ? (english ? 'Creating…' : '创建中…')
              : (english ? 'Create invite link' : '创建邀请码')}
          </button>
        </footer>
      </form>
    </ResourceDrawer>
  )
}

type ApiKeyDrawerProps = {
  english: boolean
  pending: boolean
  actionError: string | null
  onClose: () => void
  onSubmit: (
    name: string,
    role: ApiKeyRole | '',
    expiresAt: string,
  ) => Promise<Record<string, string> | null>
}

function CreateApiKeyDrawer({
  english,
  pending,
  actionError,
  onClose,
  onSubmit,
}: ApiKeyDrawerProps) {
  const [name, setName] = useState('')
  const [role, setRole] = useState<ApiKeyRole | ''>('viewer')
  const [expiresAt, setExpiresAt] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    setErrors(localizeFormErrors(await onSubmit(name, role, expiresAt), english))
  }

  return (
    <ResourceDrawer
      eyebrow={english ? 'Workspace keys' : '工作区密钥'}
      title={english ? 'New API key' : '新建 API 密钥'}
      description={english
        ? 'Keys can carry data-manager access or less. The plaintext is returned only once.'
        : '密钥只能携带数据管理员及以下的权限，明文仅在创建时返回一次。'}
      onClose={onClose}
    >
      <form className="workspace-admin__form" onSubmit={handleSubmit} noValidate>
        <label>
          <span>{english ? 'Key name' : '密钥名称'}</span>
          <input
            value={name}
            maxLength={200}
            aria-invalid={Boolean(errors.name)}
            onChange={(event) => setName(event.target.value)}
          />
          {errors.name && <small role="alert">{errors.name}</small>}
        </label>
        <label>
          <span>{english ? 'Role' : '角色'}</span>
          <ThemedSelect
            value={role}
            aria-invalid={Boolean(errors.role)}
            onChange={(event) => setRole(event.target.value as ApiKeyRole | '')}
          >
            <option value="">{english ? 'Select a role' : '请选择角色'}</option>
            {apiKeyRoles.map((item) => (
              <option key={item} value={item}>{getRoleDisplayLabel(item, english)}</option>
            ))}
          </ThemedSelect>
          {errors.role && <small role="alert">{errors.role}</small>}
        </label>
        <label>
          <span>{english ? 'Expiration' : '过期时间'}<small>{english ? ' (optional; leave blank for no expiry)' : '（可选，留空表示长期有效）'}</small></span>
          <input
            type="datetime-local"
            value={expiresAt}
            aria-invalid={Boolean(errors.expiresAt)}
            onChange={(event) => setExpiresAt(event.target.value)}
          />
          {errors.expiresAt && <small role="alert">{errors.expiresAt}</small>}
        </label>
        {actionError && <p className="workspace-admin__form-error" role="alert">{actionError}</p>}
        <footer>
          <button type="button" onClick={onClose} disabled={pending}>{english ? 'Cancel' : '取消'}</button>
          <button className="rw-button rw-button--primary" type="submit" disabled={pending}>
            {pending
              ? (english ? 'Issuing…' : '签发中…')
              : (english ? 'Issue key' : '签发密钥')}
          </button>
        </footer>
      </form>
    </ResourceDrawer>
  )
}

type TransferDrawerProps = {
  english: boolean
  members: WorkspaceMember[]
  pending: boolean
  actionError: string | null
  onClose: () => void
  onSubmit: (targetUserId: string) => void
}

function TransferOwnershipDrawer({
  english,
  members,
  pending,
  actionError,
  onClose,
  onSubmit,
}: TransferDrawerProps) {
  const [targetUserId, setTargetUserId] = useState('')
  const [error, setError] = useState<string | null>(null)

  return (
    <ResourceDrawer
      eyebrow={english ? 'Irreversible action' : '不可逆操作'}
      title={english ? 'Transfer ownership' : '移交所有权'}
      description={english
        ? 'Your role will become administrator and you cannot undo this yourself.'
        : '移交后你会降级为管理员，且无法自行撤销。'}
      onClose={onClose}
    >
      <form
        className="workspace-admin__form"
        noValidate
        onSubmit={(event) => {
          event.preventDefault()
          if (!targetUserId) {
            setError(english
              ? 'Select the member who will receive ownership.'
              : '请选择接收所有权的成员')
            return
          }
          setError(null)
          onSubmit(targetUserId)
        }}
      >
        <label>
          <span>{english ? 'New owner' : '新的所有者'}</span>
          <ThemedSelect
            value={targetUserId}
            aria-invalid={Boolean(error)}
            onChange={(event) => setTargetUserId(event.target.value)}
          >
            <option value="">{english ? 'Select a member' : '请选择成员'}</option>
            {members.map((member) => (
              <option key={member.user_id} value={member.user_id}>
                {member.display_name}{english ? ` (${member.email})` : `（${member.email}）`}
              </option>
            ))}
          </ThemedSelect>
          {error && <small role="alert">{error}</small>}
          {members.length === 0 && (
            <small>{english
              ? 'This workspace has no other members. Invite someone before transferring ownership.'
              : '这个工作区还没有其他成员，请先邀请一位再移交。'}</small>
          )}
        </label>
        {actionError && <p className="workspace-admin__form-error" role="alert">{actionError}</p>}
        <footer>
          <button type="button" onClick={onClose} disabled={pending}>{english ? 'Cancel' : '取消'}</button>
          <button
            className="rw-button rw-button--danger"
            type="submit"
            disabled={pending || members.length === 0}
          >
            {pending
              ? (english ? 'Transferring…' : '移交中…')
              : (english ? 'Transfer ownership' : '确认移交')}
          </button>
        </footer>
      </form>
    </ResourceDrawer>
  )
}

type DeleteDrawerProps = {
  english: boolean
  workspaceName: string
  pending: boolean
  actionError: string | null
  onClose: () => void
  onConfirm: () => void
}

function DeleteWorkspaceDrawer({
  english,
  workspaceName,
  pending,
  actionError,
  onClose,
  onConfirm,
}: DeleteDrawerProps) {
  const [typed, setTyped] = useState('')
  const confirmed = isDeleteConfirmationValid(typed, workspaceName)

  return (
    <ResourceModal
      eyebrow={english ? 'Irreversible action' : '不可逆操作'}
      title={english ? 'Delete workspace' : '删除工作区'}
      description={english
        ? 'Every resource will become inaccessible and cannot be restored in the product.'
        : '删除后全部资源都会不可访问，当前产品内无法恢复。'}
      onClose={onClose}
    >
      <form
        className="workspace-admin__form"
        noValidate
        onSubmit={(event) => {
          event.preventDefault()
          if (confirmed) onConfirm()
        }}
      >
        <label>
          <span>{english
            ? `Enter the workspace name “${workspaceName}” to confirm`
            : `请输入工作区名称「${workspaceName}」以确认`}</span>
          <input
            value={typed}
            autoComplete="off"
            onChange={(event) => setTyped(event.target.value)}
          />
        </label>
        {actionError && <p className="workspace-admin__form-error" role="alert">{actionError}</p>}
        <footer>
          <button type="button" onClick={onClose} disabled={pending}>{english ? 'Cancel' : '取消'}</button>
          <button
            className="rw-button rw-button--danger"
            type="submit"
            disabled={pending || !confirmed}
          >
            {pending
              ? (english ? 'Deleting…' : '删除中…')
              : (english ? 'Delete workspace' : '删除工作区')}
          </button>
        </footer>
      </form>
    </ResourceModal>
  )
}

type ConfirmDrawerProps = {
  english: boolean
  title: string
  description: string
  confirmLabel: string
  pending: boolean
  actionError: string | null
  onClose: () => void
  onConfirm: () => void
}

function ConfirmDrawer({
  english,
  title,
  description,
  confirmLabel,
  pending,
  actionError,
  onClose,
  onConfirm,
}: ConfirmDrawerProps) {
  return (
    <ResourceDrawer
      eyebrow={english ? 'Confirm action' : '确认操作'}
      title={title}
      description={description}
      onClose={onClose}
    >
      <div className="workspace-admin__form">
        {actionError && <p className="workspace-admin__form-error" role="alert">{actionError}</p>}
        <footer>
          <button type="button" onClick={onClose} disabled={pending}>
            {english ? 'Cancel' : '取消'}
          </button>
          <button
            className="rw-button rw-button--danger"
            type="button"
            disabled={pending}
            onClick={onConfirm}
          >
            {pending ? (english ? 'Processing…' : '处理中…') : confirmLabel}
          </button>
        </footer>
      </div>
    </ResourceDrawer>
  )
}
