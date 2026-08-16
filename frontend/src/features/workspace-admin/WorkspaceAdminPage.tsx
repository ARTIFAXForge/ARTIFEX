import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { KeyRound, RefreshCw, Settings2, TriangleAlert, Users } from 'lucide-react'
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
  deleteWorkspace,
  getWorkspace,
  getWorkspaceApiKeys,
  getWorkspaceMembers,
  inviteWorkspaceMember,
  removeWorkspaceMember,
  revokeWorkspaceApiKey,
  transferWorkspace,
  updateWorkspace,
} from './api'
import {
  apiKeyRoles,
  assignableWorkspaceRoles,
  buildInvitationLink,
  canManageMember,
  describeApiKeyState,
  getWorkspaceRoleLabel,
  isDeleteConfirmationValid,
  sortMembers,
  validateApiKeyForm,
  validateInviteForm,
  validateWorkspaceName,
} from './workspaceAdminLogic'
import type {
  ApiKeyRole,
  AssignableWorkspaceRole,
  WorkspaceApiKey,
  WorkspaceApiKeyCreated,
  WorkspaceDetail,
  WorkspaceInvitation,
  WorkspaceMember,
} from './types'
import './WorkspaceAdminPage.css'

type LoadState<T> =
  | { status: 'loading' }
  | { status: 'success'; data: T }
  | { status: 'error'; message: string }

type Dialog =
  | { kind: 'invite' }
  | { kind: 'api-key' }
  | { kind: 'remove-member'; member: WorkspaceMember }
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
    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) {
    return '无法连接工作区服务，请确认后端服务已启动'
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
    if (canManageMembers) setMembersState({ status: 'loading' })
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

  return (
    <section className="rw-page" aria-labelledby="workspace-admin-title">
      <ResourcePageHeader
        icon={Settings2}
        headingId="workspace-admin-title"
        eyebrow="工作区 / 治理"
        title="工作区设置"
        description="管理成员与角色、签发邀请、维护 API 密钥，以及移交或删除工作区。"
        context={<code>{workspaceId}</code>}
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
            <div><dt>标识</dt><dd><code>{workspace.slug}</code></dd></div>
            <div><dt>所属组织</dt><dd><code>{workspace.organization_id}</code></dd></div>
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
        description="服务端不会代发邮件，请把下面的链接通过可信渠道交给受邀人。"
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
