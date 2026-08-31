import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { CurrentUser, WorkspaceAccessItem } from '../auth/api'
import {
  getWorkspaceApiKeys,
  getWorkspaceInvitations,
  getWorkspaceInviteLinks,
  getWorkspaceMembers,
} from '../workspace-admin/api'
import { SettingsPage } from './SettingsPage'

vi.mock('../workspace-admin/api', () => ({
  changeWorkspaceMemberRole: vi.fn(),
  createWorkspaceApiKey: vi.fn(),
  createWorkspaceInviteLink: vi.fn(),
  deleteWorkspace: vi.fn(),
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

const currentWorkspace: WorkspaceAccessItem = {
  organization_id: 'org_1',
  organization_name: 'ARTIFEX',
  workspace_id: 'ws_1',
  workspace_name: '岗位研究',
  role: 'owner',
}

const user: CurrentUser = {
  auth_kind: 'session',
  user_id: 'usr_1',
  email: 'owner@example.com',
  display_name: '预览管理员',
  bootstrap_restricted: false,
  workspaces: [currentWorkspace],
}

function renderSettings(
  tab: 'account' | 'workspace' | 'about',
  overrides: Partial<Parameters<typeof SettingsPage>[0]> = {},
) {
  const onSelectTab = vi.fn()
  render(
    <SettingsPage
      tab={tab}
      user={user}
      currentWorkspace={currentWorkspace}
      canManageMembers
      canManageApiKeys
      canTransfer
      canDelete
      onSelectTab={onSelectTab}
      onWorkspaceChanged={() => {}}
      {...overrides}
    />,
  )
  return onSelectTab
}

beforeEach(() => {
  vi.mocked(getWorkspaceMembers).mockResolvedValue([])
  vi.mocked(getWorkspaceApiKeys).mockResolvedValue([])
  vi.mocked(getWorkspaceInvitations).mockResolvedValue([])
  vi.mocked(getWorkspaceInviteLinks).mockResolvedValue([])
})

describe('设置区的分栏', () => {
  it('三栏都在，当前栏被标成 aria-current', () => {
    renderSettings('account')

    const nav = screen.getByRole('navigation', { name: '设置分区' })
    expect(within(nav).getByRole('link', { name: '账户' })).toHaveAttribute(
      'aria-current',
      'page',
    )
    expect(within(nav).getByRole('link', { name: '工作区' })).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: '关于' })).toBeInTheDocument()
  })

  it('分栏是真链接：可以中键新开，也能被复制走', () => {
    renderSettings('account')

    const nav = screen.getByRole('navigation', { name: '设置分区' })
    expect(within(nav).getByRole('link', { name: '工作区' })).toHaveAttribute(
      'href',
      '/app/settings/workspace',
    )
  })

  it('左键点击走前端路由而不是整页跳转', async () => {
    const onSelectTab = renderSettings('account')

    await userEvent.click(
      within(screen.getByRole('navigation', { name: '设置分区' })).getByRole(
        'link',
        { name: '关于' },
      ),
    )

    expect(onSelectTab).toHaveBeenCalledWith('about')
  })
})

describe('账户栏', () => {
  it('把只影响本机的偏好摆在一起', () => {
    renderSettings('account')

    expect(screen.getByRole('group', { name: '主题' })).toBeInTheDocument()
    expect(screen.getByRole('group', { name: '强调色' })).toBeInTheDocument()
    expect(screen.getByText('界面语言')).toBeInTheDocument()
    expect(screen.getByText('账号与登录方式')).toBeInTheDocument()
    expect(
      screen.queryByText('用于链接、焦点环和少量交互提示。'),
    ).toBeNull()
  })

  it('切换主题会写进偏好，而不是只改一个高亮', async () => {
    renderSettings('account')

    const dark = within(screen.getByRole('group', { name: '主题' })).getByRole(
      'button',
      { name: '深色' },
    )
    await userEvent.click(dark)

    expect(dark).toHaveAttribute('aria-pressed', 'true')
    expect(document.documentElement.dataset.theme).toBe('dark')
  })
})

describe('工作区栏', () => {
  it('装的就是工作区管理页本身，不是另一份复制品', async () => {
    renderSettings('workspace')

    expect(
      await screen.findByRole('region', { name: '邀请' }),
    ).toBeInTheDocument()
    await waitFor(() => {
      expect(getWorkspaceMembers).toHaveBeenCalledWith('ws_1', expect.anything())
    })
    expect(screen.queryByText('基本信息')).toBeNull()
    expect(screen.queryByText('新建组织')).toBeNull()
    expect(
      screen.queryByText('成员、邀请与凭据；改动对工作区里的所有人生效。'),
    ).toBeNull()
  })

  it('没有权限时不去打管理接口', async () => {
    renderSettings('workspace', {
      canManageMembers: false,
      canManageApiKeys: false,
      canTransfer: false,
      canDelete: false,
    })

    await screen.findByRole('region', { name: '工作区管理' })
    expect(getWorkspaceInvitations).not.toHaveBeenCalled()
    expect(getWorkspaceMembers).not.toHaveBeenCalled()
  })
})

describe('关于栏', () => {
  it('把定位问题要对齐的几项摆出来', () => {
    renderSettings('about')

    expect(screen.getByText('构建时间')).toBeInTheDocument()
    expect(screen.getByText('运行模式')).toBeInTheDocument()
    // 「没有权限」最常见的原因就是角色不对，所以身份要能当场看到。
    expect(screen.getByText('角色')).toBeInTheDocument()
    expect(screen.getByText('所有者')).toBeInTheDocument()
    expect(screen.getByText('岗位研究')).toBeInTheDocument()
    expect(
      screen.queryByText('定位问题时先对齐这几项，再去比对服务端日志。'),
    ).toBeNull()
    expect(
      screen.queryByText('出现「没有权限」时，先看这里的角色对不对得上。'),
    ).toBeNull()
  })
})
