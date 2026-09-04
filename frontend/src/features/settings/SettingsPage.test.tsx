import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { SettingsTab } from '../../components/navigation/workspaceLocation'
import { ThemeToggle } from '../../components/shell/ThemeToggle'
import {
  uploadCurrentUserAvatar,
  type CurrentUser,
  type WorkspaceAccessItem,
} from '../auth/api'
import {
  getOrganizations,
  getWorkspaceApiKeys,
  getWorkspaceInvitations,
  getWorkspaceInviteLinks,
  getWorkspaceMembers,
} from '../workspace-admin/api'
import { SettingsPage } from './SettingsPage'
import {
  clearUserAvatarOverride,
  readUserAvatar,
} from './userAvatarPreference'

vi.mock('../auth/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../auth/api')>()
  return {
    ...actual,
    uploadCurrentUserAvatar: vi.fn(),
  }
})

vi.mock('../workspace-admin/api', () => ({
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

const currentWorkspace: WorkspaceAccessItem = {
  organization_id: 'org_1',
  organization_name: 'ARTIFEX',
  workspace_id: 'ws_1',
  workspace_name: '岗位研究',
  reviewer_can_run_agent: false,
  role: 'owner',
}

const user: CurrentUser = {
  auth_kind: 'session',
  user_id: 'usr_1',
  email: 'owner@example.com',
  display_name: '预览管理员',
  avatar_url: null,
  bootstrap_restricted: false,
  workspaces: [currentWorkspace],
}

function renderSettings(
  tab: SettingsTab,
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
  vi.clearAllMocks()
  window.localStorage.clear()
  clearUserAvatarOverride(user.user_id)
  vi.mocked(uploadCurrentUserAvatar).mockResolvedValue({
    avatar_url: '/api/v1/auth/me/avatar?v=4',
    content_type: 'image/png',
    size_bytes: 128,
    updated_at: '2026-09-02T01:02:03Z',
  })
  document.documentElement.lang = 'zh-CN'
  document.documentElement.removeAttribute('data-artifex-language')
  document.documentElement.removeAttribute('data-artifex-accent')
  document.documentElement.removeAttribute('data-theme')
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
  vi.mocked(getWorkspaceInvitations).mockResolvedValue([])
  vi.mocked(getWorkspaceInviteLinks).mockResolvedValue([])
})

describe('设置页的分栏', () => {
  it('只保留个人作用域，不混入工作区管理', () => {
    renderSettings('account')

    const nav = screen.getByRole('navigation', { name: '设置分区' })
    expect(within(nav).getByRole('link', { name: '个人资料' })).toHaveAttribute(
      'aria-current',
      'page',
    )
    expect(within(nav).getByRole('link', { name: '外观' })).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: '语言' })).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: '账号安全' })).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: '关于' })).toBeInTheDocument()
    expect(within(nav).queryByRole('link', { name: '工作区' })).toBeNull()
  })

  it('分栏是真链接：可以中键新开，也能被复制走', () => {
    renderSettings('account')

    const nav = screen.getByRole('navigation', { name: '设置分区' })
    expect(within(nav).getByRole('link', { name: '外观' }))
      .toHaveAttribute('href', '/app/settings/appearance')
    expect(within(nav).getByRole('link', { name: '账号安全' }))
      .toHaveAttribute('href', '/app/settings/security')
  })

  it('左键点击走前端路由而不是整页跳转', async () => {
    const onSelectTab = renderSettings('account')

    await userEvent.click(
      within(screen.getByRole('navigation', { name: '设置分区' })).getByRole(
        'link',
        { name: '语言' },
      ),
    )

    expect(onSelectTab).toHaveBeenCalledWith('language')
  })
})

describe('个人资料栏', () => {
  it('展示登录身份与头像保存范围', () => {
    renderSettings('account')

    expect(screen.getByText('预览管理员')).toBeInTheDocument()
    expect(screen.getByText('owner@example.com')).toBeInTheDocument()
    expect(screen.getByText('显示名称与邮箱跟随登录身份；头像会保存到账号并跨设备同步。'))
      .toBeInTheDocument()
    expect(screen.queryByText('这里不开放改名，避免登录身份、成员列表与审计记录出现不同名称。'))
      .toBeNull()
    expect(screen.queryByRole('group', { name: '主题' })).toBeNull()
  })

  it('可直接点击头像上传并更换显示', async () => {
    renderSettings('account')
    const avatar = new File(['avatar-bytes'], 'avatar.png', { type: 'image/png' })
    const input = document.querySelector<HTMLInputElement>('input[type="file"]')
    expect(input).not.toBeNull()
    if (!input) throw new Error('头像文件输入框未渲染')
    const inputClick = vi.spyOn(input, 'click')

    await userEvent.click(screen.getByRole('button', { name: '上传头像' }))

    expect(inputClick).toHaveBeenCalledOnce()
    expect(screen.queryByText('支持 PNG、JPEG、WebP，最大 1 MB；只保存在当前浏览器。'))
      .toBeNull()

    fireEvent.change(input, {
      target: { files: [avatar] },
    })

    await waitFor(() => {
      expect(uploadCurrentUserAvatar).toHaveBeenCalledWith(avatar)
      expect(readUserAvatar(user.user_id)).toBe('/api/v1/auth/me/avatar?v=4')
    })
    const avatarButton = screen.getByRole('button', { name: '更换头像' })
    expect(avatarButton).toBeInTheDocument()
    expect(avatarButton.querySelector('img')).toHaveAttribute(
      'src',
      '/api/v1/auth/me/avatar?v=4',
    )
    expect(screen.queryByRole('button', { name: '移除头像' })).toBeNull()
  })

  it('拒绝可能执行脚本的 SVG 头像', async () => {
    renderSettings('account')
    const avatar = new File(['<svg></svg>'], 'avatar.svg', {
      type: 'image/svg+xml',
    })
    const input = document.querySelector<HTMLInputElement>('input[type="file"]')
    expect(input).not.toBeNull()
    if (!input) throw new Error('头像文件输入框未渲染')

    fireEvent.change(input, {
      target: { files: [avatar] },
    })

    expect(await screen.findByRole('alert')).toHaveTextContent(
      '请选择 PNG、JPEG 或 WebP 图片。',
    )
    expect(readUserAvatar(user.user_id)).toBeNull()
    expect(uploadCurrentUserAvatar).not.toHaveBeenCalled()
  })

  it('首次打开时把旧的浏览器头像迁移到账号', async () => {
    window.localStorage.setItem(
      'artifex:user-avatar:v1:usr_1',
      'data:image/png;base64,YXZhdGFy',
    )

    renderSettings('account')

    await waitFor(() => {
      expect(uploadCurrentUserAvatar).toHaveBeenCalledWith(
        expect.objectContaining({ name: 'avatar.png', type: 'image/png' }),
      )
    })
    expect(window.localStorage.getItem('artifex:user-avatar:v1:usr_1')).toBeNull()
    expect(readUserAvatar(user.user_id)).toBe('/api/v1/auth/me/avatar?v=4')
  })
})

describe('外观栏', () => {
  it('集中展示只影响本机的视觉偏好', () => {
    renderSettings('appearance')

    expect(screen.getByRole('group', { name: '主题' })).toBeInTheDocument()
    expect(screen.getByRole('group', { name: '强调色' })).toBeInTheDocument()
    expect(
      screen.queryByText('用于链接、焦点环和少量交互提示。'),
    ).toBeNull()
  })

  it('切换主题会写进偏好，而不是只改一个高亮', async () => {
    renderSettings('appearance')

    const dark = within(screen.getByRole('group', { name: '主题' })).getByRole(
      'button',
      { name: '深色' },
    )
    await userEvent.click(dark)

    expect(dark).toHaveAttribute('aria-pressed', 'true')
    expect(document.documentElement.dataset.theme).toBe('dark')
  })

  it('顶栏开关与设置页共享同一份主题状态', async () => {
    renderSettings('appearance')
    render(<ThemeToggle />)

    const group = screen.getByRole('group', { name: '主题' })
    const light = within(group).getByRole('button', { name: '浅色' })
    const dark = within(group).getByRole('button', { name: '深色' })
    const toggle = screen.getByRole('button', { name: /主题：暗色/ })

    await userEvent.click(light)
    expect(toggle).toHaveAccessibleName(/主题：亮色/)

    await userEvent.click(toggle)
    expect(dark).toHaveAttribute('aria-pressed', 'true')
  })

  it('切换强调色会立即更新全局令牌并持久化', async () => {
    renderSettings('appearance')

    await userEvent.click(
      within(screen.getByRole('group', { name: '强调色' })).getByRole(
        'button',
        { name: '强调色：森林' },
      ),
    )

    expect(document.documentElement.dataset.artifexAccent).toBe('forest')
    expect(window.localStorage.getItem('artifex:accent')).toBe('forest')
    expect(screen.getByText('当前：森林')).toBeInTheDocument()
  })
})

describe('语言栏', () => {
  it('语言选择会实时切换设置区并更新文档语言', async () => {
    renderSettings('language')

    await userEvent.click(screen.getByText('界面语言'))
    await userEvent.click(screen.getByRole('button', { name: /English/ }))

    expect(screen.getByRole('heading', { name: 'Settings' })).toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: 'Settings sections' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Language' })).toHaveAttribute(
      'aria-current',
      'page',
    )
    expect(document.documentElement.lang).toBe('en-US')
    expect(window.localStorage.getItem('artifex:language')).toBe('en-US')
  })
})

describe('账号安全栏', () => {
  it('复用已有登录方式管理，不生成另一套安全设置', () => {
    renderSettings('security')

    expect(screen.getByText('账号与登录方式')).toBeInTheDocument()
    expect(screen.getByText('绑定或解绑飞书、钉钉、微信等第三方身份'))
      .toBeInTheDocument()
  })
})

describe('工作区栏', () => {
  it('装的就是工作区管理页本身，不是另一份复制品', async () => {
    renderSettings('workspace')

    expect(screen.queryByRole('navigation', { name: '设置分区' })).toBeNull()
    expect(screen.queryByRole('heading', { name: '设置' })).toBeNull()

    expect(
      await screen.findByRole('region', { name: '邀请' }),
    ).toBeInTheDocument()
    expect(
      await screen.findByRole('button', { name: '新建工作区' }),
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
    renderSettings('workspace', {
      currentWorkspace: { ...currentWorkspace, role: 'viewer' },
      canManageMembers: false,
      canManageApiKeys: false,
      canTransfer: false,
      canDelete: false,
    })

    await screen.findByText('当前 Organization 角色不能创建工作区。')
    expect(getWorkspaceInvitations).not.toHaveBeenCalled()
    expect(getWorkspaceMembers).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: '新建工作区' })).toBeNull()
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
