import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { CurrentUser, WorkspaceAccessItem } from '../auth/api'
import {
  getWorkspace,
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
      canConfigure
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
  vi.mocked(getWorkspace).mockResolvedValue({
    workspace_id: 'ws_1',
    organization_id: 'org_1',
    name: '岗位研究',
    slug: 'job-research',
    reviewer_can_run_agent: false,
    role: 'owner',
  })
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
  })

  it('把建组织从空状态页搬进设置，任何成员都能再开一条业务线', async () => {
    renderSettings('workspace')

    await userEvent.click(await screen.findByText('新建组织'))

    expect(
      screen.getByRole('textbox', { name: /组织名称/ }),
    ).toBeInTheDocument()
  })

  it('没有权限时不去打管理接口', async () => {
    renderSettings('workspace', {
      canManageMembers: false,
      canManageApiKeys: false,
      canConfigure: false,
      canTransfer: false,
      canDelete: false,
    })

    await screen.findByText('基本信息')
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
  })
})
