import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { CurrentUser } from '../features/auth/api'
import { getOrganizations } from '../features/organizations/api'
import NoWorkspacePage from './NoWorkspacePage'

const user: CurrentUser = {
  auth_kind: 'session',
  user_id: 'usr_1',
  email: 'member@example.com',
  display_name: '组织成员',
  avatar_url: null,
  bootstrap_restricted: false,
  workspaces: [],
}

const authValue = {
  user,
  isLogoutPending: false,
  switchWorkspace: vi.fn().mockResolvedValue(undefined),
  logout: vi.fn().mockResolvedValue(undefined),
  retry: vi.fn().mockResolvedValue(undefined),
}

vi.mock('../features/auth/authContext', () => ({
  useAuth: () => authValue,
}))

vi.mock('../features/auth/UserMenu', () => ({
  UserMenu: () => <button type="button">账号菜单</button>,
}))

vi.mock('../features/organizations/CreateOrganizationModal', () => ({
  CreateOrganizationModal: () => <div role="dialog" aria-label="新建组织">组织创建弹窗</div>,
}))

vi.mock('../features/organizations/OrganizationSettingsModal', () => ({
  OrganizationSettingsModal: () => <div role="dialog" aria-label="组织设置">组织设置</div>,
}))

vi.mock('../features/organizations/CreateWorkspaceDrawer', () => ({
  CreateWorkspaceDrawer: ({ organizationName }: { organizationName: string }) => (
    <div role="dialog" aria-label="新建工作区">{organizationName}</div>
  ),
}))

vi.mock('../features/organizations/api', () => ({
  getOrganizations: vi.fn(),
}))

beforeEach(() => {
  window.localStorage.clear()
  vi.clearAllMocks()
})

describe('NoWorkspacePage', () => {
  it('区分已加入 Organization 与没有可访问工作区', async () => {
    vi.mocked(getOrganizations).mockResolvedValue([
      {
        organization_id: 'org_1',
        name: '合作伙伴组织',
        slug: 'partner',
        role: 'member',
        can_create_workspace: false,
        workspaces: [],
      },
    ])
    render(<NoWorkspacePage />)

    expect(await screen.findByText('合作伙伴组织')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '当前没有可访问的工作区' })).toBeVisible()
    expect(screen.getByText(/不代表 Organization 内没有其他工作区/)).toBeVisible()
    expect(screen.getByText(/请联系 Organization 所有者或管理员/)).toBeVisible()
    expect(screen.queryByRole('button', { name: '新建工作区' })).toBeNull()
    expect(screen.getByRole('button', { name: '新建 Organization' })).toBeVisible()
  })

  it('Organization 管理员可直接发起创建工作区', async () => {
    vi.mocked(getOrganizations).mockResolvedValue([
      {
        organization_id: 'org_1',
        name: 'ARTIFEX',
        slug: 'artifex',
        role: 'admin',
        can_create_workspace: true,
        workspaces: [],
      },
    ])
    render(<NoWorkspacePage />)

    await userEvent.click(await screen.findByRole('button', { name: '新建工作区' }))
    expect(screen.getByRole('dialog', { name: '新建工作区' })).toHaveTextContent('ARTIFEX')
  })

  it('尚未加入任何 Organization 时通过居中弹窗创建组织', async () => {
    vi.mocked(getOrganizations).mockResolvedValue([])
    render(<NoWorkspacePage />)

    expect(await screen.findByText(/先创建组织，再按需添加第一个工作区/)).toBeVisible()
    await userEvent.click(screen.getByRole('button', { name: '新建 Organization' }))
    expect(screen.getByRole('dialog', { name: '新建组织' })).toBeVisible()
  })
})
