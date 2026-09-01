import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiRequestError } from '../../api/client'
import { createWorkspace } from '../organizations/api'
import {
  deleteWorkspace,
  getOrganizations,
  getWorkspaceApiKeys,
  getWorkspaceInvitations,
  getWorkspaceInviteLinks,
  getWorkspaceMembers,
  resendWorkspaceInvitation,
  rotateWorkspaceInviteLink,
} from './api'
import { WorkspaceAdminPage } from './WorkspaceAdminPage'
import type {
  WorkspaceInvitationSummary,
  WorkspaceInviteLink,
} from './types'

vi.mock('./api', () => ({
  changeWorkspaceMemberRole: vi.fn(),
  createWorkspace: vi.fn(),
  createWorkspaceApiKey: vi.fn(),
  createWorkspaceInviteLink: vi.fn(),
  deleteWorkspace: vi.fn(),
  getOrganizations: vi.fn(),
  getWorkspace: vi.fn(),
  getWorkspaceApiKeys: vi.fn(),
  getWorkspaceInvitations: vi.fn(),
  getWorkspaceInviteLinks: vi.fn(),
  getWorkspaceMembers: vi.fn(),
  inviteWorkspaceMember: vi.fn(),
  inviteWorkspaceMembersInBatch: vi.fn(),
  removeWorkspaceMember: vi.fn(),
  resendWorkspaceInvitation: vi.fn(),
  revokeWorkspaceApiKey: vi.fn(),
  revokeWorkspaceInvitation: vi.fn(),
  revokeWorkspaceInviteLink: vi.fn(),
  rotateWorkspaceInviteLink: vi.fn(),
  transferWorkspace: vi.fn(),
  updateWorkspace: vi.fn(),
}))

vi.mock('../organizations/api', () => ({
  createWorkspace: vi.fn(),
  getOrganizations: vi.fn(),
}))

const showModalDescriptor = Object.getOwnPropertyDescriptor(
  HTMLDialogElement.prototype,
  'showModal',
)
const closeDescriptor = Object.getOwnPropertyDescriptor(
  HTMLDialogElement.prototype,
  'close',
)

beforeAll(() => {
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.setAttribute('open', '')
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.removeAttribute('open')
    },
  })
})

afterAll(() => {
  if (showModalDescriptor) {
    Object.defineProperty(
      HTMLDialogElement.prototype,
      'showModal',
      showModalDescriptor,
    )
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
  }
  if (closeDescriptor) {
    Object.defineProperty(HTMLDialogElement.prototype, 'close', closeDescriptor)
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
  }
})

function makeInvitation(
  overrides: Partial<WorkspaceInvitationSummary> = {},
): WorkspaceInvitationSummary {
  return {
    invitation_id: 'inv_1',
    email: 'pending@example.com',
    role: 'analyst',
    status: 'pending',
    send_count: 1,
    invited_by_user_id: 'usr_owner',
    expires_at: '2026-09-06T00:00:00Z',
    last_sent_at: '2026-08-30T02:00:00Z',
    created_at: '2026-08-30T02:00:00Z',
    accepted_at: null,
    revoked_at: null,
    ...overrides,
  }
}

function makeInviteLink(
  overrides: Partial<WorkspaceInviteLink> = {},
): WorkspaceInviteLink {
  return {
    invite_link_id: 'ilk_1',
    label: '2026 秋招宣讲会',
    code_prefix: 'il_preview_0000',
    role: 'viewer',
    status: 'active',
    max_uses: 30,
    used_count: 7,
    expires_at: '2026-09-13T00:00:00Z',
    revoked_at: null,
    last_used_at: '2026-08-30T01:00:00Z',
    created_by_user_id: 'usr_owner',
    created_at: '2026-08-25T00:00:00Z',
    ...overrides,
  }
}

function renderPage(onWorkspaceChanged: () => void | Promise<void> = () => {}) {
  return render(
    <WorkspaceAdminPage
      organizationId="org_1"
      organizationName="ARTIFEX"
      workspaceId="ws_1"
      workspaceName="岗位研究"
      canManageMembers
      canManageApiKeys
      canTransfer
      canDelete
      onWorkspaceChanged={onWorkspaceChanged}
    />,
  )
}

/** 表格行按第一格的文本定位，避免依赖行序。 */
function rowFor(text: string): HTMLElement {
  const cell = screen.getByText(text)
  const row = cell.closest('tr')
  if (!row) throw new Error(`没有找到包含「${text}」的表格行`)
  return row
}

/**
 * 「待接受」这类词同时是漏斗的术语和行内的状态徽标，按文本直接取会命中多个。
 * 这里认 `<dt>` —— 漏斗那一份 —— 再读它旁边的数字。
 */
function funnelValue(board: HTMLElement, label: string): string {
  const term = within(board)
    .getAllByText(label)
    .find((node) => node.tagName === 'DT')
  if (!term) throw new Error(`漏斗里没有「${label}」这一项`)
  return term.nextElementSibling?.textContent ?? ''
}

beforeEach(() => {
  window.localStorage.clear()
  vi.mocked(createWorkspace).mockReset()
  vi.mocked(deleteWorkspace).mockReset()
  vi.mocked(getOrganizations).mockResolvedValue([
    {
      organization_id: 'org_1',
      name: 'ARTIFEX',
      slug: 'artifex',
      role: 'owner',
      can_create_workspace: true,
      workspaces: [],
    },
  ])
  vi.mocked(getWorkspaceMembers).mockResolvedValue([])
  vi.mocked(getWorkspaceApiKeys).mockResolvedValue([])
  vi.mocked(getWorkspaceInvitations).mockResolvedValue([
    makeInvitation(),
    makeInvitation({
      invitation_id: 'inv_2',
      email: 'joined@example.com',
      status: 'accepted',
      accepted_at: '2026-08-29T00:00:00Z',
    }),
    makeInvitation({
      invitation_id: 'inv_3',
      email: 'stale@example.com',
      status: 'expired',
      send_count: 3,
    }),
  ])
  vi.mocked(getWorkspaceInviteLinks).mockResolvedValue([makeInviteLink()])
})

describe('WorkspaceAdminPage language', () => {
  it('renders the invitation system in English when selected', async () => {
    window.localStorage.setItem('artifex:language', 'en-US')
    renderPage()

    const invitations = await screen.findByRole('region', {
      name: 'Invitations',
    })
    expect(funnelValue(invitations, 'Sent')).toBe('3')
    expect(funnelValue(invitations, 'Acceptance')).toBe('33%')
    expect(
      within(rowFor('pending@example.com')).getByRole('button', {
        name: 'Resend',
      }),
    ).toBeInTheDocument()

    const inviteLinks = screen.getByRole('region', { name: 'Invite links' })
    expect(within(inviteLinks).getByText('7 / 30')).toBeInTheDocument()
    expect(
      within(inviteLinks).getByRole('button', { name: 'New invite link' }),
    ).toBeInTheDocument()
  })
})

describe('WorkspaceAdminPage 创建工作区', () => {
  it('在已有 Organization 中创建第二个工作区并刷新身份列表', async () => {
    const onWorkspaceChanged = vi.fn()
    vi.mocked(createWorkspace).mockResolvedValue({
      workspace_id: 'ws_2',
      organization_id: 'org_1',
      name: '校园招聘',
      slug: 'campus-recruiting',
      reviewer_can_run_agent: false,
      role: 'owner',
    })
    render(
      <WorkspaceAdminPage
        organizationId="org_1"
        organizationName="ARTIFEX"
        workspaceId="ws_1"
        workspaceName="岗位研究"
        canManageMembers
        canManageApiKeys
        canTransfer
        canDelete
        onWorkspaceChanged={onWorkspaceChanged}
      />,
    )

    const panel = await screen.findByRole('region', { name: '工作区' })
    expect(within(panel).getByText(/ARTIFEX/)).toBeInTheDocument()
    await userEvent.click(
      await within(panel).findByRole('button', { name: '新建工作区' }),
    )
    await userEvent.type(
      screen.getByRole('textbox', { name: '工作区名称' }),
      '  校园招聘  ',
    )
    await userEvent.click(screen.getByRole('button', { name: '创建工作区' }))

    await waitFor(() => expect(createWorkspace).toHaveBeenCalledTimes(1))
    expect(createWorkspace).toHaveBeenCalledWith(
      'org_1',
      { name: '校园招聘' },
      { idempotencyKey: expect.stringMatching(/^artifex-workspace-create-/) },
    )
    expect(onWorkspaceChanged).not.toHaveBeenCalled()
    expect(screen.getByText('工作区「校园招聘」已创建')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '留在当前工作区' }))
    expect(onWorkspaceChanged).toHaveBeenCalledTimes(1)
  })

  it('网络结果不明确时，相同名称重试会复用 Idempotency-Key', async () => {
    vi.mocked(createWorkspace)
      .mockRejectedValueOnce(
        new ApiRequestError(0, 'NETWORK_ERROR', '无法连接服务，请检查网络后重试'),
      )
      .mockResolvedValueOnce({
        workspace_id: 'ws_2',
        organization_id: 'org_1',
        name: '校园招聘',
        slug: 'campus-recruiting',
        reviewer_can_run_agent: false,
        role: 'owner',
      })
    renderPage()

    await userEvent.click(
      await screen.findByRole('button', { name: '新建工作区' }),
    )
    await userEvent.type(
      screen.getByRole('textbox', { name: '工作区名称' }),
      '校园招聘',
    )
    await userEvent.click(screen.getByRole('button', { name: '创建工作区' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('创建结果尚不明确')

    await userEvent.click(screen.getByRole('button', { name: '安全重试本次创建' }))
    await waitFor(() => expect(createWorkspace).toHaveBeenCalledTimes(2))
    expect(vi.mocked(createWorkspace).mock.calls[1]?.[2].idempotencyKey).toBe(
      vi.mocked(createWorkspace).mock.calls[0]?.[2].idempotencyKey,
    )
  })

  it('Organization 权限被服务端拒绝时保留表单并说明权限层级', async () => {
    vi.mocked(createWorkspace).mockRejectedValue(
      new ApiRequestError(403, 'FORBIDDEN', '没有权限'),
    )
    renderPage()

    await userEvent.click(
      await screen.findByRole('button', { name: '新建工作区' }),
    )
    await userEvent.type(
      screen.getByRole('textbox', { name: '工作区名称' }),
      '校园招聘',
    )
    await userEvent.click(screen.getByRole('button', { name: '创建工作区' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Organization 角色已无法创建工作区',
    )
    expect(screen.getByRole('textbox', { name: '工作区名称' })).toHaveValue(
      '校园招聘',
    )
  })

  it('按 Organization 权限开放入口，不从 Workspace 管理权限推断', async () => {
    render(
      <WorkspaceAdminPage
        organizationId="org_1"
        organizationName="ARTIFEX"
        workspaceId="ws_1"
        workspaceName="岗位研究"
        canManageMembers={false}
        canManageApiKeys={false}
        canTransfer={false}
        canDelete={false}
        onWorkspaceChanged={() => {}}
      />,
    )

    expect(
      await screen.findByRole('button', { name: '新建工作区' }),
    ).toBeInTheDocument()
    expect(getWorkspaceMembers).not.toHaveBeenCalled()
  })
})

describe('WorkspaceAdminPage 删除工作区', () => {
  it('使用居中确认弹窗并允许删除最后一个工作区', async () => {
    vi.mocked(deleteWorkspace).mockResolvedValue(undefined)
    const onWorkspaceChanged = vi.fn().mockResolvedValue(undefined)
    renderPage(onWorkspaceChanged)

    await userEvent.click(await screen.findByRole('button', { name: '删除工作区' }))
    const modal = screen.getByRole('dialog', { name: '删除工作区' })
    expect(modal).toHaveClass('rw-modal')
    await userEvent.type(within(modal).getByRole('textbox'), '岗位研究')
    await userEvent.click(within(modal).getByRole('button', { name: '删除工作区' }))

    await waitFor(() => expect(deleteWorkspace).toHaveBeenCalledWith('ws_1'))
    expect(onWorkspaceChanged).toHaveBeenCalledOnce()
  })
})

describe('WorkspaceAdminPage 拉新面板', () => {
  it('把邀请逐条摆成看板，并给出可读的转化统计', async () => {
    renderPage()

    const board = await screen.findByRole('region', { name: '邀请' })

    // 三条邀请：1 待接受、1 已加入、1 已过期；接受率的分母不含已撤销，所以是 1/3。
    expect(funnelValue(board, '已发出')).toBe('3')
    expect(funnelValue(board, '待接受')).toBe('1')
    expect(funnelValue(board, '已加入')).toBe('1')
    expect(funnelValue(board, '已过期')).toBe('1')
    expect(funnelValue(board, '接受率')).toBe('33%')

    expect(
      within(rowFor('pending@example.com')).getByText('待接受'),
    ).toBeInTheDocument()
    expect(
      within(rowFor('stale@example.com')).getByText('已过期'),
    ).toBeInTheDocument()
    // 重复催过的那条要能被看出来，否则「发了几次」这一列没有意义。
    expect(rowFor('stale@example.com')).toHaveTextContent('3')
    expect(screen.queryByText('基本信息')).toBeNull()
    expect(screen.queryByRole('heading', { name: '工作区设置' })).toBeNull()
    expect(
      screen.queryByText(/接受率的分母不含已撤销的邀请/),
    ).toBeNull()

    const members = screen.getByRole('region', { name: '成员' })
    expect(within(members).getByRole('button', { name: '刷新' })).toBeInTheDocument()
    expect(
      within(members).getByRole('button', { name: '邀请成员' }),
    ).toBeInTheDocument()
  })

  it('只对还能追的邀请给出重发与撤销', async () => {
    renderPage()
    await screen.findByRole('region', { name: '邀请' })

    const pending = within(rowFor('pending@example.com'))
    expect(pending.getByRole('button', { name: '重发' })).toBeInTheDocument()
    expect(pending.getByRole('button', { name: '撤销' })).toBeInTheDocument()

    // 已加入的人要靠「移除成员」处理，在这里给按钮只会得到 409。
    const joined = within(rowFor('joined@example.com'))
    expect(joined.queryByRole('button', { name: '重发' })).toBeNull()
    expect(joined.queryByRole('button', { name: '撤销' })).toBeNull()
  })

  it('重发后当场显示新链接，因为明文只回这一次', async () => {
    vi.mocked(resendWorkspaceInvitation).mockResolvedValue({
      invitation_id: 'inv_1',
      email: 'pending@example.com',
      role: 'analyst',
      token: 'fresh-token',
      expires_at: '2026-09-06T00:00:00Z',
    })
    renderPage()
    await screen.findByRole('region', { name: '邀请' })

    await userEvent.click(
      within(rowFor('pending@example.com')).getByRole('button', { name: '重发' }),
    )

    await waitFor(() => {
      expect(resendWorkspaceInvitation).toHaveBeenCalledWith('ws_1', 'inv_1')
    })
    expect(
      await screen.findByText(
        `${window.location.origin}/accept-invitation?token=fresh-token`,
      ),
    ).toBeInTheDocument()
  })
})

describe('WorkspaceAdminPage 邀请码面板', () => {
  it('把用量、上限与有效状态摆在一行里', async () => {
    renderPage()

    const panel = await screen.findByRole('region', { name: '邀请码' })
    const row = within(rowFor('2026 秋招宣讲会'))

    expect(within(panel).getByText('il_preview_0000')).toBeInTheDocument()
    expect(row.getByText('7 次 / 30')).toBeInTheDocument()
    expect(row.getByText('可用')).toBeInTheDocument()
    expect(row.getByRole('button', { name: '轮换' })).toBeInTheDocument()
    expect(row.getByRole('button', { name: '吊销' })).toBeInTheDocument()
  })

  it('轮换后给出可以直接分发的加入链接', async () => {
    vi.mocked(rotateWorkspaceInviteLink).mockResolvedValue({
      ...makeInviteLink(),
      code: 'il_rotated_code',
    })
    renderPage()
    await screen.findByRole('region', { name: '邀请码' })

    await userEvent.click(
      within(rowFor('2026 秋招宣讲会')).getByRole('button', { name: '轮换' }),
    )

    await waitFor(() => {
      expect(rotateWorkspaceInviteLink).toHaveBeenCalledWith('ws_1', 'ilk_1')
    })
    expect(
      await screen.findByText(`${window.location.origin}/join?code=il_rotated_code`),
    ).toBeInTheDocument()
  })

  it('吊销后不再提供轮换，因为吊销是终态', async () => {
    vi.mocked(getWorkspaceInviteLinks).mockResolvedValue([
      makeInviteLink({ status: 'revoked', revoked_at: '2026-08-30T03:00:00Z' }),
    ])
    renderPage()
    await screen.findByRole('region', { name: '邀请码' })

    const row = within(rowFor('2026 秋招宣讲会'))
    expect(row.getByText('已吊销')).toBeInTheDocument()
    expect(row.queryByRole('button', { name: '轮换' })).toBeNull()
    expect(row.queryByRole('button', { name: '吊销' })).toBeNull()
  })
})

describe('WorkspaceAdminPage 权限边界', () => {
  it('没有成员管理权限时两块面板都不出现，也不去打接口', async () => {
    vi.mocked(getOrganizations).mockResolvedValueOnce([
      {
        organization_id: 'org_1',
        name: 'ARTIFEX',
        slug: 'artifex',
        role: 'member',
        can_create_workspace: false,
        workspaces: [],
      },
    ])
    render(
      <WorkspaceAdminPage
        organizationId="org_1"
        organizationName="ARTIFEX"
        workspaceId="ws_1"
        workspaceName="岗位研究"
        canManageMembers={false}
        canManageApiKeys={false}
        canTransfer={false}
        canDelete={false}
        onWorkspaceChanged={() => {}}
      />,
    )
    expect(screen.getByRole('region', { name: '工作区管理' })).toBeInTheDocument()

    expect(
      await screen.findByText('当前 Organization 角色不能创建工作区。'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: '邀请' })).toBeNull()
    expect(screen.queryByRole('region', { name: '邀请码' })).toBeNull()
    expect(screen.queryByRole('button', { name: '新建工作区' })).toBeNull()
    expect(getWorkspaceInvitations).not.toHaveBeenCalled()
    expect(getWorkspaceInviteLinks).not.toHaveBeenCalled()
  })
})
