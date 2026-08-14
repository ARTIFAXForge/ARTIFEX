import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  buildApiKeyPath,
  buildApiKeysPath,
  buildInvitationsPath,
  buildMemberPath,
  buildMembersPath,
  buildWorkspacePath,
} from './api.ts'
import {
  apiKeyRoles,
  assignableWorkspaceRoles,
  buildInvitationLink,
  canManageMember,
  describeApiKeyState,
  getWorkspaceRoleLabel,
  isApiKeyActive,
  isDeleteConfirmationValid,
  sortMembers,
  validateApiKeyForm,
  validateInviteForm,
  validateWorkspaceName,
} from './workspaceAdminLogic.ts'
import type { WorkspaceApiKey, WorkspaceMember } from './types.ts'

function makeMember(
  overrides: Partial<WorkspaceMember> = {},
): WorkspaceMember {
  return {
    user_id: 'usr_1',
    email: 'member@example.com',
    display_name: '成员',
    role: 'analyst',
    joined_at: '2026-08-01T00:00:00Z',
    ...overrides,
  }
}

function makeKey(overrides: Partial<WorkspaceApiKey> = {}): WorkspaceApiKey {
  return {
    api_key_id: 'key_1',
    name: '导入流水线',
    token_prefix: 'ak_live_abc',
    role: 'data_manager',
    expires_at: null,
    revoked_at: null,
    last_used_at: null,
    created_at: '2026-08-01T00:00:00Z',
    ...overrides,
  }
}

describe('workspace admin request paths', () => {
  it('encodes identifiers into every runtime path', () => {
    assert.equal(buildWorkspacePath('ws/1'), '/workspaces/ws%2F1')
    assert.equal(buildMembersPath('ws 1'), '/workspaces/ws%201/members')
    assert.equal(
      buildMemberPath('ws1', 'usr/2'),
      '/workspaces/ws1/members/usr%2F2',
    )
    assert.equal(buildInvitationsPath('ws1'), '/workspaces/ws1/invitations')
    assert.equal(buildApiKeysPath('ws1'), '/workspaces/ws1/api-keys')
    assert.equal(buildApiKeyPath('ws1', 'key 2'), '/workspaces/ws1/api-keys/key%202')
  })
})

describe('assignable role sets', () => {
  it('never offers owner through the member role endpoint', () => {
    assert.ok(
      !(assignableWorkspaceRoles as string[]).includes('owner'),
      '所有权只能通过 transfer 接口移交',
    )
    assert.deepEqual(assignableWorkspaceRoles, [
      'admin',
      'data_manager',
      'reviewer',
      'analyst',
      'viewer',
    ])
  })

  it('never offers owner or admin authority to an API key', () => {
    assert.ok(!(apiKeyRoles as string[]).includes('owner'))
    assert.ok(!(apiKeyRoles as string[]).includes('admin'))
    assert.deepEqual(apiKeyRoles, [
      'data_manager',
      'reviewer',
      'analyst',
      'viewer',
    ])
  })

  it('labels every assignable role in Chinese', () => {
    for (const role of assignableWorkspaceRoles) {
      const label = getWorkspaceRoleLabel(role)
      assert.ok(!label.startsWith('未知角色'), role)
    }
    assert.equal(getWorkspaceRoleLabel('owner'), '所有者')
    assert.equal(getWorkspaceRoleLabel('root'), '未知角色（root）')
  })
})

describe('invite validation', () => {
  it('requires an email and a role', () => {
    const result = validateInviteForm('', '')
    assert.equal(result.ok, false)
    if (result.ok) return
    assert.equal(result.errors.email, '请填写受邀人邮箱')
    assert.equal(result.errors.role, '请选择成员角色')
  })

  it('rejects an obviously malformed address', () => {
    const result = validateInviteForm('not-an-email', 'analyst')
    assert.equal(result.ok, false)
    if (result.ok) return
    assert.equal(result.errors.email, '邮箱格式不正确')
  })

  it('trims the address before sending', () => {
    const result = validateInviteForm('  new@example.com  ', 'reviewer')
    assert.equal(result.ok, true)
    if (!result.ok) return
    assert.deepEqual(result.value, {
      email: 'new@example.com',
      role: 'reviewer',
    })
  })
})

describe('api key validation', () => {
  it('requires a name and a role', () => {
    const result = validateApiKeyForm('', '', '')
    assert.equal(result.ok, false)
    if (result.ok) return
    assert.equal(result.errors.name, '请填写密钥名称')
    assert.equal(result.errors.role, '请选择密钥角色')
  })

  it('omits expires_at when left blank', () => {
    const result = validateApiKeyForm('流水线', 'analyst', '   ')
    assert.equal(result.ok, true)
    if (!result.ok) return
    assert.deepEqual(result.value, { name: '流水线', role: 'analyst' })
  })

  it('rejects an expiry in the past', () => {
    const result = validateApiKeyForm('流水线', 'analyst', '2000-01-01T00:00:00Z')
    assert.equal(result.ok, false)
    if (result.ok) return
    assert.equal(result.errors.expiresAt, '过期时间必须晚于当前时间')
  })

  it('rejects an unparseable expiry', () => {
    const result = validateApiKeyForm('流水线', 'analyst', '不是时间')
    assert.equal(result.ok, false)
    if (result.ok) return
    assert.equal(result.errors.expiresAt, '过期时间格式不正确')
  })

  it('normalizes a future expiry to ISO', () => {
    const future = new Date(Date.now() + 86_400_000)
    const result = validateApiKeyForm('流水线', 'viewer', future.toISOString())
    assert.equal(result.ok, true)
    if (!result.ok) return
    assert.equal(result.value.expires_at, future.toISOString())
  })
})

describe('workspace name validation', () => {
  it('rejects a blank name', () => {
    const result = validateWorkspaceName('   ')
    assert.equal(result.ok, false)
  })

  it('rejects a name beyond the server limit', () => {
    const result = validateWorkspaceName('x'.repeat(201))
    assert.equal(result.ok, false)
    if (result.ok) return
    assert.equal(result.errors.name, '工作区名称不能超过 200 个字符')
  })

  it('trims a valid name', () => {
    const result = validateWorkspaceName('  研究工作区  ')
    assert.equal(result.ok, true)
    if (!result.ok) return
    assert.deepEqual(result.value, { name: '研究工作区' })
  })
})

describe('destructive confirmation', () => {
  it('requires the workspace name typed back exactly', () => {
    assert.equal(isDeleteConfirmationValid('研究工作区', '研究工作区'), true)
    assert.equal(isDeleteConfirmationValid('  研究工作区 ', '研究工作区'), true)
    assert.equal(isDeleteConfirmationValid('研究工作', '研究工作区'), false)
    assert.equal(isDeleteConfirmationValid('', ''), false)
  })
})

describe('api key state', () => {
  const now = Date.parse('2026-08-14T00:00:00Z')

  it('treats a key without an expiry as long lived', () => {
    assert.equal(isApiKeyActive(makeKey(), now), true)
    assert.equal(describeApiKeyState(makeKey(), now), '长期有效')
  })

  it('treats a revoked key as inactive regardless of expiry', () => {
    const key = makeKey({
      revoked_at: '2026-08-10T00:00:00Z',
      expires_at: '2027-01-01T00:00:00Z',
    })
    assert.equal(isApiKeyActive(key, now), false)
    assert.equal(describeApiKeyState(key, now), '已吊销')
  })

  it('distinguishes an expired key from a valid one', () => {
    const expired = makeKey({ expires_at: '2026-08-01T00:00:00Z' })
    const valid = makeKey({ expires_at: '2026-09-01T00:00:00Z' })
    assert.equal(isApiKeyActive(expired, now), false)
    assert.equal(describeApiKeyState(expired, now), '已过期')
    assert.equal(isApiKeyActive(valid, now), true)
    assert.equal(describeApiKeyState(valid, now), '有效')
  })
})

describe('member presentation', () => {
  it('never offers member actions on the owner', () => {
    assert.equal(canManageMember(makeMember({ role: 'owner' })), false)
    assert.equal(canManageMember(makeMember({ role: 'admin' })), true)
  })

  it('orders members by authority then display name', () => {
    const sorted = sortMembers([
      makeMember({ user_id: 'u3', role: 'viewer', display_name: '张三' }),
      makeMember({ user_id: 'u1', role: 'owner', display_name: '李四' }),
      makeMember({ user_id: 'u2', role: 'admin', display_name: '王五' }),
    ])
    assert.deepEqual(sorted.map((member) => member.user_id), ['u1', 'u2', 'u3'])
  })
})

describe('invitation link', () => {
  it('builds an accept link the admin can deliver manually', () => {
    assert.equal(
      buildInvitationLink('tok_abc', 'https://artifex.example.com/'),
      'https://artifex.example.com/accept-invitation?token=tok_abc',
    )
  })

  it('encodes a token containing url characters', () => {
    assert.equal(
      buildInvitationLink('a/b+c', 'https://x.test'),
      'https://x.test/accept-invitation?token=a%2Fb%2Bc',
    )
  })
})
