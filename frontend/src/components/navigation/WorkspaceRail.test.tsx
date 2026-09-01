import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import type { CurrentUser, WorkspaceAccessItem } from '../../features/auth/api'
import { WorkspaceRail } from './WorkspaceRail'

function makeWorkspace(
  overrides: Partial<WorkspaceAccessItem> = {},
): WorkspaceAccessItem {
  return {
    organization_id: 'org_1',
    organization_name: 'ARTIFEX',
    workspace_id: 'ws_1',
    workspace_name: '岗位研究',
    role: 'owner',
    reviewer_can_run_agent: false,
    ...overrides,
  }
}

function makeUser(workspace: WorkspaceAccessItem): CurrentUser {
  return {
    auth_kind: 'session',
    user_id: 'usr_1',
    email: 'owner@example.com',
    display_name: '预览管理员',
    bootstrap_restricted: false,
    workspaces: [workspace],
  }
}

function renderRail(
  workspace: WorkspaceAccessItem,
  onSelectSection = vi.fn(),
) {
  render(
    <WorkspaceRail
      activeSection="dashboard"
      user={makeUser(workspace)}
      currentWorkspace={workspace}
      switchingWorkspaceId={null}
      isLogoutPending={false}
      isNavigationOpen={false}
      onSelectSection={onSelectSection}
      onSwitchWorkspace={() => Promise.resolve()}
      onWorkspacesChanged={() => Promise.resolve()}
      onLogout={() => Promise.resolve()}
    />,
  )
  return onSelectSection
}

describe('侧栏的工作区管理入口', () => {
  it('使用无底色的大核心品牌标识', () => {
    renderRail(makeWorkspace())

    const navigation = screen.getByRole('complementary', { name: '工作区主导航' })
    const brandMark = navigation.querySelector('.workspace-navigation__mark img')

    expect(brandMark).toHaveAttribute('src', '/artifex-agent-mark.png')
    expect(brandMark).toHaveAttribute('alt', '')
  })

  it('将 Agent 工作台标记为轻量主入口', () => {
    renderRail(makeWorkspace())

    expect(screen.getByRole('button', { name: 'Agent 工作台' }))
      .toHaveClass('is-featured')
  })

  it('为抽取记录保留独立的带勾剪贴板图标', () => {
    renderRail(makeWorkspace())

    const entry = screen.getByRole('button', { name: '抽取记录' })
    expect(entry.querySelector('.lucide-clipboard-check')).not.toBeNull()
  })

  it('以统一语言图标替代中英文缩写方块', () => {
    renderRail(makeWorkspace())

    const languageButton = screen.getByRole('button', { name: '切换界面语言' })
    expect(languageButton).not.toHaveTextContent('EN')
    expect(languageButton.querySelector('.lucide-languages')).not.toBeNull()
  })

  it('与个人偏好分开，仍走工作区管理区块', async () => {
    const onSelectSection = renderRail(makeWorkspace())
    const utility = screen.getByRole('navigation', { name: '工作区配置' })
    const entry = within(utility).getByRole('button', { name: '工作区管理' })

    await userEvent.click(entry)

    expect(onSelectSection).toHaveBeenCalledWith('settings')
  })

  it('查看者不看到团队管理入口', () => {
    renderRail(makeWorkspace({ role: 'viewer' }))

    expect(screen.queryByRole('navigation', { name: '工作区配置' })).toBeNull()
  })

  it('仅在工作区授权后向审核员显示 Agent 入口', () => {
    const { unmount } = render(
      <WorkspaceRail
        activeSection="dashboard"
        user={makeUser(makeWorkspace({ role: 'reviewer' }))}
        currentWorkspace={makeWorkspace({ role: 'reviewer' })}
        switchingWorkspaceId={null}
        isLogoutPending={false}
        isNavigationOpen={false}
        onSelectSection={vi.fn()}
        onSwitchWorkspace={() => Promise.resolve()}
        onWorkspacesChanged={() => Promise.resolve()}
        onLogout={() => Promise.resolve()}
      />,
    )

    expect(screen.queryByRole('button', { name: 'Agent 工作台' })).toBeNull()
    unmount()

    renderRail(makeWorkspace({
      role: 'reviewer',
      reviewer_can_run_agent: true,
    }))
    expect(screen.getByRole('button', { name: 'Agent 工作台' })).toBeVisible()
  })
})

describe('侧栏账号菜单', () => {
  it('展开后是个人偏好，不再与工作区管理同名', async () => {
    const onSelectSection = renderRail(makeWorkspace())

    await userEvent.click(
      screen.getByRole('button', { name: /账号菜单/ }),
    )

    const menu = await screen.findByRole('dialog', { name: '预览管理员' })
    expect(within(menu).queryByText('预')).toBeNull()
    const preferences = within(menu).getByText('个人偏好')
    expect(preferences).toBeInTheDocument()
    expect(within(menu).getByText('Ctrl + ,')).toBeInTheDocument()
    expect(within(menu).queryByText('获取帮助')).toBeNull()
    expect(within(menu).queryByText('查看更新日志')).toBeNull()
    expect(within(menu).queryByText('了解更多')).toBeNull()
    expect(within(menu).getByText('退出登录')).toBeInTheDocument()

    await userEvent.click(preferences)
    expect(onSelectSection).toHaveBeenCalledWith('preferences')
  })
})
