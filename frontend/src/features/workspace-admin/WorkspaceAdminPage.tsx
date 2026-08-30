import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  KeyRound,
  Link2,
  MailPlus,
  RefreshCw,
  Settings2,
  TriangleAlert,
  Users,
} from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import {
  ResourceDrawer,
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
} from '../../components/workspace/ResourceWorkspace'
import {
  changeWorkspaceMemberRole,
  createWorkspaceApiKey,
  createWorkspaceInviteLink,
  deleteWorkspace,
  getWorkspace,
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
  updateWorkspace,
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
  validateWorkspaceName,
} from './workspaceAdminLogic'
import type {
  ApiKeyRole,
  AssignableWorkspaceRole,
  BatchInvitationResult,
  InviteLinkRole,
  WorkspaceApiKey,
  WorkspaceApiKeyCreated,
  WorkspaceDetail,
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

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    if (error.status === 403) {
      return '当前角色没有该管理权限，请联系工作区所有者。'
    }
    if (error.status === 404) {
      return '目标对象不存在，可能已被其他管理员处理。'
    }
    if (error.status === 409) {
      return `${error.message}（请刷新后重试）`
    }
    return error.message
  }

  if (error instanceof TypeError) {
    return '工作区服务暂不可用，请稍后重试'
  }

  if (error instanceof Error) return error.message
  return '发生未知错误'
}

function formatDateTime(value: string | null): string {
  if (!value) return '—'
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export type WorkspaceAdminPageProps = {
  workspaceId: string
  workspaceName: string
  /** Mirrors member.manage on the server. */
  canManageMembers: boolean
  /** Mirrors api_key.manage. */
  canManageApiKeys: boolean
  /** Mirrors workspace.configure. */
  canConfigure: boolean
  /** Mirrors workspace.transfer (owner only). */
  canTransfer: boolean
  /** Mirrors workspace.delete (owner only). */
  canDelete: boolean
  /** Lets the shell refresh /auth/me after the workspace changes or disappears. */
  onWorkspaceChanged: () => void
}

export function WorkspaceAdminPage({
  workspaceId,
  workspaceName,
  canManageMembers,
  canManageApiKeys,
  canConfigure,
  canTransfer,
  canDelete,
  onWorkspaceChanged,
}: WorkspaceAdminPageProps) {
  const [workspaceState, setWorkspaceState] = useState<LoadState<WorkspaceDetail>>({
    status: 'loading',
  })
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
  const [nameDraft, setNameDraft] = useState(workspaceName)
  const [nameError, setNameError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()

    void getWorkspace(workspaceId, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return
        setWorkspaceState({ status: 'success', data })
        setNameDraft(data.name)
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setWorkspaceState({ status: 'error', message: getErrorMessage(error) })
      })

    return () => controller.abort()
  }, [workspaceId, version])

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
        setMembersState({ status: 'error', message: getErrorMessage(error) })
      })

    return () => controller.abort()
  }, [workspaceId, version, canManageMembers])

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
        setInvitationsState({ status: 'error', message: getErrorMessage(error) })
      })

    return () => controller.abort()
  }, [workspaceId, version, canManageMembers])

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
        setInviteLinksState({ status: 'error', message: getErrorMessage(error) })
      })

    return () => controller.abort()
  }, [workspaceId, version, canManageMembers])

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
        setKeysState({ status: 'error', message: getErrorMessage(error) })
      })

    return () => controller.abort()
  }, [workspaceId, version, canManageApiKeys])

  const reload = useCallback(() => {
    setWorkspaceState({ status: 'loading' })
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
      if (options.refreshShell) onWorkspaceChanged()
      reload()
    } catch (error) {
      setActionError(getErrorMessage(error))
      setPendingAction(false)
    }
  }

  async function saveWorkspaceName(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const validated = validateWorkspaceName(nameDraft)
    if (!validated.ok) {
      setNameError(validated.errors.name)
      return
    }
    setNameError(null)
    if (pendingAction) return
    setPendingAction(true)
    try {
      await updateWorkspace(workspaceId, { name: validated.value.name })
      setFeedback('工作区名称已更新。')
      onWorkspaceChanged()
      reload()
    } catch (error) {
      setNameError(getErrorMessage(error))
    } finally {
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
      setInvitationsState({ status: 'error', message: getErrorMessage(error) })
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
      setInviteLinksState({ status: 'error', message: getErrorMessage(error) })
    } finally {
      setPendingAction(false)
    }
  }

  async function toggleReviewerAgent(next: boolean) {
    if (pendingAction) return
    setPendingAction(true)
    try {
      await updateWorkspace(workspaceId, { reviewer_can_run_agent: next })
      setFeedback(
        next
          ? '已允许审核员发起 Agent 运行。'
          : '已取消审核员的 Agent 运行权限。',
      )
      reload()
    } catch (error) {
      setFeedback(null)
      setWorkspaceState({ status: 'error', message: getErrorMessage(error) })
    } finally {
      setPendingAction(false)
    }
  }

  const workspace = workspaceState.status === 'success' ? workspaceState.data : null
  const members = membersState.status === 'success' ? membersState.data : []
  const apiKeys = keysState.status === 'success' ? keysState.data : []
  const invitations =
    invitationsState.status === 'success' ? invitationsState.data : []
  const inviteLinks =
    inviteLinksState.status === 'success' ? inviteLinksState.data : []
  const funnel = summariseInvitationFunnel(invitations)

  return (
    <section className="rw-page" aria-labelledby="workspace-admin-title">
      <ResourcePageHeader
        icon={Settings2}
        headingId="workspace-admin-title"
        eyebrow="工作区 / 治理"
        title="工作区设置"
        actions={
          <button className="rw-button" type="button" onClick={reload}>
            <RefreshCw size={15} aria-hidden="true" />刷新
          </button>
        }
      />

      {feedback && (
        <ResourceFeedback
          tone="success"
          title="操作已完成"
          action={
            <button
              className="rw-button rw-button--quiet"
              type="button"
              onClick={() => setFeedback(null)}
            >
              关闭
            </button>
          }
        >
          {feedback}
        </ResourceFeedback>
      )}

      {workspaceState.status === 'loading' && (
        <ResourceFeedback tone="loading">正在读取工作区信息……</ResourceFeedback>
      )}

      {workspaceState.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="工作区信息不可用"
          action={
            <button className="rw-button" type="button" onClick={reload}>
              <RefreshCw size={15} aria-hidden="true" />重新加载
            </button>
          }
        >
          {workspaceState.message}
        </ResourceFeedback>
      )}

      {workspace && (
        <section className="workspace-admin__panel" aria-labelledby="workspace-admin-basics">
          <h2 id="workspace-admin-basics">基本信息</h2>
          {canConfigure ? (
            <form className="workspace-admin__form" onSubmit={saveWorkspaceName}>
              <label>
                <span>工作区名称</span>
                <input
                  value={nameDraft}
                  maxLength={200}
                  aria-invalid={Boolean(nameError)}
                  onChange={(event) => setNameDraft(event.target.value)}
                />
                {nameError && <small role="alert">{nameError}</small>}
              </label>
              <button
                className="rw-button rw-button--primary"
                type="submit"
                disabled={pendingAction || nameDraft.trim() === workspace.name}
              >
                保存名称
              </button>
            </form>
          ) : (
            <dl className="workspace-admin__facts">
              <div><dt>名称</dt><dd>{workspace.name}</dd></div>
            </dl>
          )}

          <dl className="workspace-admin__facts">
            <div><dt>我的角色</dt><dd>{workspace.role ? getWorkspaceRoleLabel(workspace.role) : '—'}</dd></div>
          </dl>

          {canConfigure && (
            <label className="workspace-admin__toggle">
              <input
                type="checkbox"
                checked={workspace.reviewer_can_run_agent}
                disabled={pendingAction}
                onChange={(event) => void toggleReviewerAgent(event.target.checked)}
              />
              <span>
                <strong>允许审核员发起 Agent 运行</strong>
                <small>默认关闭；开启后审核员与分析师拥有同等的 Agent 运行权限。</small>
              </span>
            </label>
          )}
        </section>
      )}

      {canManageMembers && (
        <section className="workspace-admin__panel" aria-labelledby="workspace-admin-members">
          <div className="workspace-admin__panel-head">
            <h2 id="workspace-admin-members"><Users size={16} aria-hidden="true" />成员</h2>
            <button
              className="rw-button rw-button--primary"
              type="button"
              onClick={() => {
                setFeedback(null)
                setIssuedInvitation(null)
                setDialog({ kind: 'invite' })
              }}
            >
              邀请成员
            </button>
          </div>

          {membersState.status === 'loading' && (
            <ResourceFeedback tone="loading">正在读取成员列表……</ResourceFeedback>
          )}
          {membersState.status === 'error' && (
            <ResourceFeedback tone="error" title="成员列表不可用">
              {membersState.message}
            </ResourceFeedback>
          )}
          {membersState.status === 'success' && (
            members.length === 0 ? (
              <ResourceEmpty title="暂无成员" description="邀请第一位协作者加入这个工作区。" />
            ) : (
              <div className="workspace-admin__table-scroll">
                <table className="workspace-admin__table">
                  <thead>
                    <tr>
                      <th scope="col">成员</th>
                      <th scope="col">角色</th>
                      <th scope="col">加入时间</th>
                      <th scope="col"><span className="rw-visually-hidden">操作</span></th>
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
                            <select
                              value={member.role}
                              disabled={pendingAction}
                              aria-label={`${member.display_name} 的角色`}
                              onChange={(event) => {
                                const role = event.target.value as AssignableWorkspaceRole
                                void runAction(
                                  () => changeWorkspaceMemberRole(workspaceId, member.user_id, { role }),
                                  `${member.display_name} 的角色已改为${getWorkspaceRoleLabel(role)}。`,
                                )
                              }}
                            >
                              {assignableWorkspaceRoles.map((role) => (
                                <option key={role} value={role}>
                                  {getWorkspaceRoleLabel(role)}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <span className="workspace-admin__owner-tag">
                              {getWorkspaceRoleLabel(member.role)}
                            </span>
                          )}
                        </td>
                        <td>{formatDateTime(member.joined_at)}</td>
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
                              移除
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
              <MailPlus size={16} aria-hidden="true" />邀请
            </h2>
            <button
              className="rw-button"
              type="button"
              onClick={() => {
                setFeedback(null)
                setDialog({ kind: 'batch-invite' })
              }}
            >
              批量邀请
            </button>
          </div>

          <dl className="workspace-admin__funnel">
            <div>
              <dt>已发出</dt>
              <dd>{funnel.total}</dd>
            </div>
            <div>
              <dt>待接受</dt>
              <dd>{funnel.pending}</dd>
            </div>
            <div>
              <dt>已加入</dt>
              <dd>{funnel.accepted}</dd>
            </div>
            <div>
              <dt>已过期</dt>
              <dd>{funnel.expired}</dd>
            </div>
            <div>
              <dt>已撤销</dt>
              <dd>{funnel.revoked}</dd>
            </div>
            <div>
              <dt>接受率</dt>
              <dd>{formatPercentage(funnel.acceptanceRate)}</dd>
            </div>
          </dl>
          <p className="workspace-admin__hint">
            接受率的分母不含已撤销的邀请，撤销是管理动作而不是没转化。平均发送{' '}
            {funnel.averageSends.toFixed(1)} 次，高于 1 说明有人被反复催过。
          </p>

          {resentInvitation && (
            <ResourceFeedback
              tone="notice"
              title="新的邀请链接只显示这一次"
              action={
                <button
                  className="rw-button rw-button--quiet"
                  type="button"
                  onClick={() => setResentInvitation(null)}
                >
                  我已保存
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
                {resentInvitation.email} 的旧链接已失效，请把这条交给他。
              </span>
            </ResourceFeedback>
          )}

          {invitationsState.status === 'loading' && (
            <ResourceFeedback tone="loading">正在读取邀请列表……</ResourceFeedback>
          )}
          {invitationsState.status === 'error' && (
            <ResourceFeedback tone="error" title="邀请列表不可用">
              {invitationsState.message}
            </ResourceFeedback>
          )}
          {invitationsState.status === 'success' && (
            invitations.length === 0 ? (
              <ResourceEmpty
                title="暂无邀请记录"
                description="逐个邀请或批量邀请后，这里会显示每条邀请的状态与转化。"
              />
            ) : (
              <div className="workspace-admin__table-scroll">
                <table className="workspace-admin__table">
                  <thead>
                    <tr>
                      <th scope="col">受邀邮箱</th>
                      <th scope="col">角色</th>
                      <th scope="col">状态</th>
                      <th scope="col">发送次数</th>
                      <th scope="col">最近发送</th>
                      <th scope="col">过期时间</th>
                      <th scope="col"><span className="rw-visually-hidden">操作</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {invitations.map((invitation) => (
                      <tr key={invitation.invitation_id}>
                        <td><strong>{invitation.email}</strong></td>
                        <td>{getWorkspaceRoleLabel(invitation.role)}</td>
                        <td>
                          <span
                            className={`workspace-admin__status workspace-admin__status--${invitation.status}`}
                          >
                            {invitationStatusLabels[invitation.status]}
                          </span>
                        </td>
                        <td>{invitation.send_count}</td>
                        <td>{formatDateTime(invitation.last_sent_at)}</td>
                        <td>{formatDateTime(invitation.expires_at)}</td>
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
                                重发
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
                                  撤销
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
              <Link2 size={16} aria-hidden="true" />邀请码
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
              新建邀请码
            </button>
          </div>

          <p className="workspace-admin__hint">
            一条链接发给一群人，按用途标签归因加入量。邀请码不授予管理员权限，请按可用次数和有效期收口。
          </p>

          {issuedInviteLink && (
            <ResourceFeedback
              tone="notice"
              title="邀请链接只显示这一次"
              action={
                <button
                  className="rw-button rw-button--quiet"
                  type="button"
                  onClick={() => setIssuedInviteLink(null)}
                >
                  我已保存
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
                关闭后无法再次读取；需要重新分发时用「轮换」换一条新的。
              </span>
            </ResourceFeedback>
          )}

          {inviteLinksState.status === 'loading' && (
            <ResourceFeedback tone="loading">正在读取邀请码……</ResourceFeedback>
          )}
          {inviteLinksState.status === 'error' && (
            <ResourceFeedback tone="error" title="邀请码不可用">
              {inviteLinksState.message}
            </ResourceFeedback>
          )}
          {inviteLinksState.status === 'success' && (
            inviteLinks.length === 0 ? (
              <ResourceEmpty
                title="暂无邀请码"
                description="为一次校招宣讲或一个内部群签发一条限次限期的加入链接。"
              />
            ) : (
              <div className="workspace-admin__table-scroll">
                <table className="workspace-admin__table">
                  <thead>
                    <tr>
                      <th scope="col">用途</th>
                      <th scope="col">前缀</th>
                      <th scope="col">角色</th>
                      <th scope="col">状态</th>
                      <th scope="col">已用</th>
                      <th scope="col">过期时间</th>
                      <th scope="col"><span className="rw-visually-hidden">操作</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {inviteLinks.map((inviteLink) => (
                      <tr key={inviteLink.invite_link_id}>
                        <td><strong>{inviteLink.label}</strong></td>
                        <td><code>{inviteLink.code_prefix}</code></td>
                        <td>{getWorkspaceRoleLabel(inviteLink.role)}</td>
                        <td>
                          <span
                            className={`workspace-admin__status workspace-admin__status--${inviteLink.status}`}
                          >
                            {inviteLinkStatusLabels[inviteLink.status]}
                          </span>
                        </td>
                        <td>{describeInviteLinkUsage(inviteLink)}</td>
                        <td>{formatDateTime(inviteLink.expires_at)}</td>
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
                                轮换
                              </button>
                              <button
                                className="rw-button rw-button--quiet"
                                type="button"
                                onClick={() => {
                                  setFeedback(null)
                                  setDialog({ kind: 'revoke-invite-link', inviteLink })
                                }}
                              >
                                吊销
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
            <h2 id="workspace-admin-keys"><KeyRound size={16} aria-hidden="true" />API 密钥</h2>
            <button
              className="rw-button rw-button--primary"
              type="button"
              onClick={() => {
                setFeedback(null)
                setIssuedApiKey(null)
                setDialog({ kind: 'api-key' })
              }}
            >
              新建密钥
            </button>
          </div>

          {issuedApiKey && (
            <ResourceFeedback
              tone="notice"
              title="密钥只显示这一次"
              action={
                <button
                  className="rw-button rw-button--quiet"
                  type="button"
                  onClick={() => setIssuedApiKey(null)}
                >
                  我已保存
                </button>
              }
            >
              <code className="workspace-admin__secret">{issuedApiKey.token}</code>
              <span>关闭后无法再次读取，请立即保存到安全的位置。</span>
            </ResourceFeedback>
          )}

          {keysState.status === 'loading' && (
            <ResourceFeedback tone="loading">正在读取 API 密钥……</ResourceFeedback>
          )}
          {keysState.status === 'error' && (
            <ResourceFeedback tone="error" title="API 密钥不可用">
              {keysState.message}
            </ResourceFeedback>
          )}
          {keysState.status === 'success' && (
            apiKeys.length === 0 ? (
              <ResourceEmpty title="暂无 API 密钥" description="为自动化流水线签发一个受限角色的密钥。" />
            ) : (
              <div className="workspace-admin__table-scroll">
                <table className="workspace-admin__table">
                  <thead>
                    <tr>
                      <th scope="col">名称</th>
                      <th scope="col">前缀</th>
                      <th scope="col">角色</th>
                      <th scope="col">状态</th>
                      <th scope="col">最近使用</th>
                      <th scope="col"><span className="rw-visually-hidden">操作</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {apiKeys.map((apiKey) => (
                      <tr key={apiKey.api_key_id}>
                        <td><strong>{apiKey.name}</strong></td>
                        <td><code>{apiKey.token_prefix}</code></td>
                        <td>{getWorkspaceRoleLabel(apiKey.role)}</td>
                        <td>{describeApiKeyState(apiKey)}</td>
                        <td>{formatDateTime(apiKey.last_used_at)}</td>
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
                              吊销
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
            <TriangleAlert size={16} aria-hidden="true" />不可逆操作
          </h2>
          <div className="workspace-admin__danger-actions">
            {canTransfer && (
              <div>
                <strong>移交所有权</strong>
                <p>把所有者身份转给同一工作区的另一位成员，你会降级为管理员。</p>
                <button
                  className="rw-button"
                  type="button"
                  onClick={() => {
                    setFeedback(null)
                    setDialog({ kind: 'transfer' })
                  }}
                >
                  移交所有权
                </button>
              </div>
            )}
            {canDelete && (
              <div>
                <strong>删除工作区</strong>
                <p>删除后其中的数据源、导入、岗位与图谱都不再可访问。</p>
                <button
                  className="rw-button rw-button--danger"
                  type="button"
                  onClick={() => {
                    setFeedback(null)
                    setDialog({ kind: 'delete' })
                  }}
                >
                  删除工作区
                </button>
              </div>
            )}
          </div>
        </section>
      )}

      {dialog?.kind === 'invite' && (
        <InviteMemberDrawer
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
              setActionError(getErrorMessage(error))
            } finally {
              setPendingAction(false)
            }
            return null
          }}
        />
      )}

      {dialog?.kind === 'batch-invite' && (
        <BatchInviteDrawer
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
              setActionError(getErrorMessage(error))
              return { errors: null, result: null }
            } finally {
              setPendingAction(false)
            }
          }}
        />
      )}

      {dialog?.kind === 'invite-link' && (
        <CreateInviteLinkDrawer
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
              setFeedback(`邀请码「${created.label}」已创建。`)
              closeDialog()
              reload()
            } catch (error) {
              setActionError(getErrorMessage(error))
              setPendingAction(false)
            }
            return null
          }}
        />
      )}

      {dialog?.kind === 'revoke-invitation' && (
        <ConfirmDrawer
          title="撤销邀请"
          description={`${dialog.invitation.email} 手中的链接会立即失效；如果只是想换一条新链接，请改用「重发」。`}
          confirmLabel="确认撤销"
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
              `${dialog.invitation.email} 的邀请已撤销。`,
            )
          }
        />
      )}

      {dialog?.kind === 'revoke-invite-link' && (
        <ConfirmDrawer
          title="吊销邀请码"
          description={`「${dialog.inviteLink.label}」会立即失效，已经拿到链接但还没加入的人都会被挡下。吊销不可撤销，之后只能新建。`}
          confirmLabel="确认吊销"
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
              `邀请码「${dialog.inviteLink.label}」已吊销。`,
            )
          }
        />
      )}

      {dialog?.kind === 'api-key' && (
        <CreateApiKeyDrawer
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
              setFeedback(`密钥「${created.name}」已签发。`)
              closeDialog()
              reload()
            } catch (error) {
              setActionError(getErrorMessage(error))
              setPendingAction(false)
            }
            return null
          }}
        />
      )}

      {dialog?.kind === 'remove-member' && (
        <ConfirmDrawer
          title="移除成员"
          description={`${dialog.member.display_name}（${dialog.member.email}）将失去这个工作区的全部访问权限。`}
          confirmLabel="确认移除"
          pending={pendingAction}
          actionError={actionError}
          onClose={closeDialog}
          onConfirm={() =>
            runAction(
              () => removeWorkspaceMember(workspaceId, dialog.member.user_id),
              `${dialog.member.display_name} 已被移除。`,
            )
          }
        />
      )}

      {dialog?.kind === 'revoke-key' && (
        <ConfirmDrawer
          title="吊销 API 密钥"
          description={`密钥「${dialog.apiKey.name}」（${dialog.apiKey.token_prefix}）会立即失效，使用它的自动化流程会开始报错。`}
          confirmLabel="确认吊销"
          pending={pendingAction}
          actionError={actionError}
          onClose={closeDialog}
          onConfirm={() =>
            runAction(
              () => revokeWorkspaceApiKey(workspaceId, dialog.apiKey.api_key_id),
              `密钥「${dialog.apiKey.name}」已吊销。`,
            )
          }
        />
      )}

      {dialog?.kind === 'transfer' && (
        <TransferOwnershipDrawer
          members={members.filter((member) => canManageMember(member))}
          pending={pendingAction}
          actionError={actionError}
          onClose={closeDialog}
          onSubmit={(targetUserId) =>
            runAction(
              () => transferWorkspace(workspaceId, { target_user_id: targetUserId }),
              '所有权已移交，你的角色已降级为管理员。',
              { refreshShell: true },
            )
          }
        />
      )}

      {dialog?.kind === 'delete' && workspace && (
        <DeleteWorkspaceDrawer
          workspaceName={workspace.name}
          pending={pendingAction}
          actionError={actionError}
          onClose={closeDialog}
          onConfirm={() =>
            runAction(
              () => deleteWorkspace(workspaceId),
              `工作区「${workspace.name}」已删除。`,
              { refreshShell: true },
            )
          }
        />
      )}
    </section>
  )
}

type InviteDrawerProps = {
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
    setErrors((await onSubmit(email, role)) ?? {})
  }

  if (issuedInvitation) {
    const link = buildInvitationLink(
      issuedInvitation.token,
      window.location.origin,
    )
    return (
      <ResourceDrawer
        eyebrow="工作区成员"
        title="邀请已签发"
        description="请通过可信渠道把链接交给受邀人。"
        onClose={onClose}
      >
        <div className="workspace-admin__invitation">
          <dl className="workspace-admin__facts">
            <div><dt>受邀邮箱</dt><dd>{issuedInvitation.email}</dd></div>
            <div><dt>角色</dt><dd>{getWorkspaceRoleLabel(issuedInvitation.role)}</dd></div>
            <div><dt>过期时间</dt><dd>{formatDateTime(issuedInvitation.expires_at)}</dd></div>
          </dl>
          <label>
            <span>一次性接受链接</span>
            <textarea readOnly rows={3} value={link} />
          </label>
          <p className="workspace-admin__hint">
            链接只能使用一次。请勿通过公开渠道转发。
          </p>
          <footer>
            <button className="rw-button rw-button--primary" type="button" onClick={onClose}>
              完成
            </button>
          </footer>
        </div>
      </ResourceDrawer>
    )
  }

  return (
    <ResourceDrawer
      eyebrow="工作区成员"
      title="邀请成员"
      description="签发一次性接受链接；所有者身份只能通过移交获得。"
      onClose={onClose}
    >
      <form className="workspace-admin__form" onSubmit={handleSubmit} noValidate>
        <label>
          <span>受邀人邮箱</span>
          <input
            type="email"
            value={email}
            aria-invalid={Boolean(errors.email)}
            onChange={(event) => setEmail(event.target.value)}
          />
          {errors.email && <small role="alert">{errors.email}</small>}
        </label>
        <label>
          <span>角色</span>
          <select
            value={role}
            aria-invalid={Boolean(errors.role)}
            onChange={(event) =>
              setRole(event.target.value as AssignableWorkspaceRole | '')
            }
          >
            <option value="">请选择角色</option>
            {assignableWorkspaceRoles.map((item) => (
              <option key={item} value={item}>{getWorkspaceRoleLabel(item)}</option>
            ))}
          </select>
          {errors.role && <small role="alert">{errors.role}</small>}
        </label>
        {actionError && <p className="workspace-admin__form-error" role="alert">{actionError}</p>}
        <footer>
          <button type="button" onClick={onClose} disabled={pending}>取消</button>
          <button className="rw-button rw-button--primary" type="submit" disabled={pending}>
            {pending ? '签发中…' : '签发邀请'}
          </button>
        </footer>
      </form>
    </ResourceDrawer>
  )
}

type BatchInviteDrawerProps = {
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
    setErrors(outcome.errors ?? {})
    if (outcome.result) setResult(outcome.result)
  }

  if (result) {
    return (
      <ResourceDrawer
        eyebrow="工作区成员"
        title="批量邀请结果"
        description="每条链接只能使用一次，请分别通过可信渠道交给对应的人。"
        onClose={onClose}
      >
        <div className="workspace-admin__invitation">
          {result.issued.length > 0 && (
            <label>
              <span>已签发 {result.issued.length} 条</span>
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
              <strong>跳过 {result.skipped.length} 条</strong>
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
            关闭后无法再次读取这些链接。需要补发时在邀请列表里对单条使用「重发」。
          </p>
          <footer>
            <button
              className="rw-button rw-button--primary"
              type="button"
              onClick={onClose}
            >
              完成
            </button>
          </footer>
        </div>
      </ResourceDrawer>
    )
  }

  return (
    <ResourceDrawer
      eyebrow="工作区成员"
      title="批量邀请"
      description={`一次最多 ${INVITE_BATCH_MAX_EMAILS} 人，粘贴即可：换行、逗号、分号、空格都能分隔。`}
      onClose={onClose}
    >
      <form className="workspace-admin__form" onSubmit={handleSubmit} noValidate>
        <label>
          <span>受邀人邮箱</span>
          <textarea
            rows={6}
            value={raw}
            aria-invalid={Boolean(errors.emails)}
            onChange={(event) => setRaw(event.target.value)}
          />
          {errors.emails && <small role="alert">{errors.emails}</small>}
        </label>
        <label>
          <span>角色</span>
          <select
            value={role}
            aria-invalid={Boolean(errors.role)}
            onChange={(event) =>
              setRole(event.target.value as AssignableWorkspaceRole | '')
            }
          >
            <option value="">请选择角色</option>
            {assignableWorkspaceRoles.map((item) => (
              <option key={item} value={item}>{getWorkspaceRoleLabel(item)}</option>
            ))}
          </select>
          {errors.role && <small role="alert">{errors.role}</small>}
        </label>
        {actionError && <p className="workspace-admin__form-error" role="alert">{actionError}</p>}
        <footer>
          <button type="button" onClick={onClose} disabled={pending}>取消</button>
          <button className="rw-button rw-button--primary" type="submit" disabled={pending}>
            {pending ? '签发中…' : '批量签发'}
          </button>
        </footer>
      </form>
    </ResourceDrawer>
  )
}

type InviteLinkDrawerProps = {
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
    setErrors((await onSubmit(label, role, maxUses, expiresAt)) ?? {})
  }

  return (
    <ResourceDrawer
      eyebrow="工作区成员"
      title="新建邀请码"
      description="一条链接发给一群人。邀请码不授予所有者或管理员权限。"
      onClose={onClose}
    >
      <form className="workspace-admin__form" onSubmit={handleSubmit} noValidate>
        <label>
          <span>用途标签</span>
          <input
            value={label}
            maxLength={200}
            placeholder="例如：2026 秋招宣讲会"
            aria-invalid={Boolean(errors.label)}
            onChange={(event) => setLabel(event.target.value)}
          />
          {errors.label && <small role="alert">{errors.label}</small>}
        </label>
        <label>
          <span>加入角色</span>
          <select
            value={role}
            aria-invalid={Boolean(errors.role)}
            onChange={(event) => setRole(event.target.value as InviteLinkRole | '')}
          >
            <option value="">请选择角色</option>
            {inviteLinkRoles.map((item) => (
              <option key={item} value={item}>{getWorkspaceRoleLabel(item)}</option>
            ))}
          </select>
          {errors.role && <small role="alert">{errors.role}</small>}
        </label>
        <label>
          <span>可用次数（留空表示不限）</span>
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
          <span>过期时间（留空表示长期有效）</span>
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
          <button type="button" onClick={onClose} disabled={pending}>取消</button>
          <button className="rw-button rw-button--primary" type="submit" disabled={pending}>
            {pending ? '创建中…' : '创建邀请码'}
          </button>
        </footer>
      </form>
    </ResourceDrawer>
  )
}

type ApiKeyDrawerProps = {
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
    setErrors((await onSubmit(name, role, expiresAt)) ?? {})
  }

  return (
    <ResourceDrawer
      eyebrow="工作区密钥"
      title="新建 API 密钥"
      description="密钥只能携带数据管理员及以下的权限，明文仅在创建时返回一次。"
      onClose={onClose}
    >
      <form className="workspace-admin__form" onSubmit={handleSubmit} noValidate>
        <label>
          <span>密钥名称</span>
          <input
            value={name}
            maxLength={200}
            aria-invalid={Boolean(errors.name)}
            onChange={(event) => setName(event.target.value)}
          />
          {errors.name && <small role="alert">{errors.name}</small>}
        </label>
        <label>
          <span>角色</span>
          <select
            value={role}
            aria-invalid={Boolean(errors.role)}
            onChange={(event) => setRole(event.target.value as ApiKeyRole | '')}
          >
            <option value="">请选择角色</option>
            {apiKeyRoles.map((item) => (
              <option key={item} value={item}>{getWorkspaceRoleLabel(item)}</option>
            ))}
          </select>
          {errors.role && <small role="alert">{errors.role}</small>}
        </label>
        <label>
          <span>过期时间<small>（可选，留空表示长期有效）</small></span>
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
          <button type="button" onClick={onClose} disabled={pending}>取消</button>
          <button className="rw-button rw-button--primary" type="submit" disabled={pending}>
            {pending ? '签发中…' : '签发密钥'}
          </button>
        </footer>
      </form>
    </ResourceDrawer>
  )
}

type TransferDrawerProps = {
  members: WorkspaceMember[]
  pending: boolean
  actionError: string | null
  onClose: () => void
  onSubmit: (targetUserId: string) => void
}

function TransferOwnershipDrawer({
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
      eyebrow="不可逆操作"
      title="移交所有权"
      description="移交后你会降级为管理员，且无法自行撤销。"
      onClose={onClose}
    >
      <form
        className="workspace-admin__form"
        noValidate
        onSubmit={(event) => {
          event.preventDefault()
          if (!targetUserId) {
            setError('请选择接收所有权的成员')
            return
          }
          setError(null)
          onSubmit(targetUserId)
        }}
      >
        <label>
          <span>新的所有者</span>
          <select
            value={targetUserId}
            aria-invalid={Boolean(error)}
            onChange={(event) => setTargetUserId(event.target.value)}
          >
            <option value="">请选择成员</option>
            {members.map((member) => (
              <option key={member.user_id} value={member.user_id}>
                {member.display_name}（{member.email}）
              </option>
            ))}
          </select>
          {error && <small role="alert">{error}</small>}
          {members.length === 0 && (
            <small>这个工作区还没有其他成员，请先邀请一位再移交。</small>
          )}
        </label>
        {actionError && <p className="workspace-admin__form-error" role="alert">{actionError}</p>}
        <footer>
          <button type="button" onClick={onClose} disabled={pending}>取消</button>
          <button
            className="rw-button rw-button--danger"
            type="submit"
            disabled={pending || members.length === 0}
          >
            {pending ? '移交中…' : '确认移交'}
          </button>
        </footer>
      </form>
    </ResourceDrawer>
  )
}

type DeleteDrawerProps = {
  workspaceName: string
  pending: boolean
  actionError: string | null
  onClose: () => void
  onConfirm: () => void
}

function DeleteWorkspaceDrawer({
  workspaceName,
  pending,
  actionError,
  onClose,
  onConfirm,
}: DeleteDrawerProps) {
  const [typed, setTyped] = useState('')
  const confirmed = isDeleteConfirmationValid(typed, workspaceName)

  return (
    <ResourceDrawer
      eyebrow="不可逆操作"
      title="删除工作区"
      description="删除后无法恢复，其中的全部资源都会不可访问。"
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
          <span>请输入工作区名称「{workspaceName}」以确认</span>
          <input
            value={typed}
            autoComplete="off"
            onChange={(event) => setTyped(event.target.value)}
          />
        </label>
        {actionError && <p className="workspace-admin__form-error" role="alert">{actionError}</p>}
        <footer>
          <button type="button" onClick={onClose} disabled={pending}>取消</button>
          <button
            className="rw-button rw-button--danger"
            type="submit"
            disabled={pending || !confirmed}
          >
            {pending ? '删除中…' : '永久删除'}
          </button>
        </footer>
      </form>
    </ResourceDrawer>
  )
}

type ConfirmDrawerProps = {
  title: string
  description: string
  confirmLabel: string
  pending: boolean
  actionError: string | null
  onClose: () => void
  onConfirm: () => void
}

function ConfirmDrawer({
  title,
  description,
  confirmLabel,
  pending,
  actionError,
  onClose,
  onConfirm,
}: ConfirmDrawerProps) {
  return (
    <ResourceDrawer eyebrow="确认操作" title={title} description={description} onClose={onClose}>
      <div className="workspace-admin__form">
        {actionError && <p className="workspace-admin__form-error" role="alert">{actionError}</p>}
        <footer>
          <button type="button" onClick={onClose} disabled={pending}>取消</button>
          <button
            className="rw-button rw-button--danger"
            type="button"
            disabled={pending}
            onClick={onConfirm}
          >
            {pending ? '处理中…' : confirmLabel}
          </button>
        </footer>
      </div>
    </ResourceDrawer>
  )
}
