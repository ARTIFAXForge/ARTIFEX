import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

import type { CurrentUser, WorkspaceAccessItem } from '../auth/api'
import { AgentTestPage } from './AgentTestPage'

const workspace: WorkspaceAccessItem = {
  organization_id: 'org_1',
  organization_name: 'ARTIFEX',
  workspace_id: 'ws_1',
  workspace_name: '岗位研究',
  role: 'owner',
  reviewer_can_run_agent: false,
}

const user: CurrentUser = {
  auth_kind: 'development',
  user_id: 'usr_1',
  email: 'owner@example.com',
  display_name: '预览管理员',
  avatar_url: null,
  bootstrap_restricted: false,
  workspaces: [workspace],
}

describe('AgentTestPage language adaptation', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  it('keeps the established Chinese surface by default', () => {
    render(<AgentTestPage user={user} currentWorkspace={workspace} />)

    expect(screen.getByRole('heading', { name: '让 Agent 开始工作' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '新建测试' })).toBeInTheDocument()
    expect(screen.getByRole('complementary', { name: 'Agent 调试检查器' })).toBeInTheDocument()
  })

  it('renders the complete initial test and inspector surface in English', () => {
    window.localStorage.setItem('artifex:language', 'en-US')

    render(<AgentTestPage user={user} currentWorkspace={workspace} />)

    expect(screen.getByRole('heading', { name: 'Start working with Agent' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'New test' })).toBeInTheDocument()
    expect(screen.getByRole('complementary', { name: 'Agent debug inspector' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Connection and recovery' })).toBeInTheDocument()
    expect(screen.queryByText('从一条消息开始')).not.toBeInTheDocument()
  })
})
