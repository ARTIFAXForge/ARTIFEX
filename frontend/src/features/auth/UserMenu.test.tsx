import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { CurrentUser, WorkspaceAccessItem } from './api'
import { UserMenu } from './UserMenu'
import { consumeSSOBindingCallback } from './accountApi'

vi.mock('./accountApi', () => ({
  consumeSSOBindingCallback: vi.fn(),
}))

vi.mock('./AccountSecurityPanel', () => ({
  AccountSecurityPanel: () => (
    <div role="dialog" aria-label="账号与登录方式">已打开</div>
  ),
}))

const workspace: WorkspaceAccessItem = {
  workspace_id: 'ws_1',
  workspace_name: '岗位研究',
  organization_id: 'org_1',
  organization_name: '示例组织',
  role: 'owner',
}

const user: CurrentUser = {
  auth_kind: 'session',
  user_id: 'user_1',
  email: 'owner@example.com',
  display_name: '预览管理员',
  bootstrap_restricted: false,
  workspaces: [workspace],
}

describe('UserMenu SSO 回调所有权', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(consumeSSOBindingCallback).mockReturnValue({
      feedback: { tone: 'success', message: '钉钉账号已绑定。', provider: 'dingtalk' },
      verificationProvider: 'dingtalk',
      nextSearch: '',
    })
  })

  it('响应式壳层的两个菜单只由指定实例消费一次回调', async () => {
    const common = {
      user,
      currentWorkspace: workspace,
      switchingWorkspaceId: null,
      isLogoutPending: false,
      onSwitchWorkspace: vi.fn().mockResolvedValue(undefined),
      onLogout: vi.fn().mockResolvedValue(undefined),
    }

    render(
      <>
        <UserMenu {...common} handleSSOBindingCallback={false} />
        <UserMenu {...common} placement="rail" />
      </>,
    )

    await waitFor(() => {
      expect(consumeSSOBindingCallback).toHaveBeenCalledTimes(1)
    })
    expect(screen.getByRole('dialog', { name: '账号与登录方式' })).toBeVisible()
  })
})
