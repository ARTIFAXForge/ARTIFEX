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
      onLogout={() => Promise.resolve()}
    />,
  )
  return onSelectSection
}

describe('侧栏的配置入口', () => {
  it('把设置渲染成一个真正可见的条目', async () => {
    // 这条入口此前只存在于 navigationConfig 里：侧栏把 utility 组过滤掉，
    // 又没有任何地方渲染它，于是配置里有、界面上没有。
    const onSelectSection = renderRail(makeWorkspace())
    const utility = screen.getByRole('navigation', { name: '工作区配置' })
    const entry = within(utility).getByRole('button', { name: /设置/ })

    await userEvent.click(entry)

    expect(onSelectSection).toHaveBeenCalledWith('settings')
  })

  it('查看者也能进设置——账户偏好不该被成员管理权限挡住', () => {
    renderRail(makeWorkspace({ role: 'viewer' }))

    const utility = screen.getByRole('navigation', { name: '工作区配置' })
    expect(within(utility).getByRole('button', { name: /设置/ })).toBeEnabled()
  })
})

describe('侧栏账号菜单', () => {
  it('展开后能看到设置入口，而不是只翻了个箭头', async () => {
    renderRail(makeWorkspace())

    await userEvent.click(
      screen.getByRole('button', { name: /账号菜单/ }),
    )

    const menu = await screen.findByRole('dialog', { name: '预览管理员' })
    expect(within(menu).getByText('设置')).toBeInTheDocument()
    expect(within(menu).getByText('Ctrl + ,')).toBeInTheDocument()
  })
})
