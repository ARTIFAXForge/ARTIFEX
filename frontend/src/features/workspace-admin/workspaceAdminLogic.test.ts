import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  buildApiKeyPath,
  buildApiKeysPath,
  buildInvitationPath,
  buildInvitationsPath,
  buildInviteLinkPath,
  buildInviteLinksPath,
  buildMemberPath,
  buildMembersPath,
  buildWorkspacePath,
} from './api.ts'
import {
  INVITE_BATCH_MAX_EMAILS,
  apiKeyRoles,
  assignableWorkspaceRoles,
  buildInvitationLink,
  buildInviteLinkUrl,
  canActOnInvitation,
  canManageMember,
  canRotateInviteLink,
  describeApiKeyState,
  describeInviteLinkUsage,
  formatPercentage,
  getWorkspaceRoleLabel,
  inviteLinkRoles,
  isApiKeyActive,
  isDeleteConfirmationValid,
  parseEmailList,
  sortMembers,
  summariseInvitationFunnel,
  validateApiKeyForm,
  validateBatchInviteForm,
  validateInviteForm,
  validateInviteLinkForm,
  validateWorkspaceName,
} from './workspaceAdminLogic.ts'
import type {
  WorkspaceApiKey,
  WorkspaceInvitationSummary,
  WorkspaceInviteLink,
  WorkspaceMember,
} from './types.ts'

function makeInvitation(
  overrides: Partial<WorkspaceInvitationSummary> = {},
): WorkspaceInvitationSummary {
  return {
    invitation_id: 'inv_1',
    email: 'member@example.com',
    role: 'analyst',
    status: 'pending',
    send_count: 1,
    invited_by_user_id: 'usr_owner',
    expires_at: '2026-09-01T00:00:00Z',
    last_sent_at: '2026-08-25T00:00:00Z',
    created_at: '2026-08-25T00:00:00Z',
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
    label: '秋招宣讲',
    code_prefix: 'il_preview_0000',
    role: 'viewer',
    status: 'active',
    max_uses: null,
    used_count: 0,
    expires_at: null,
    revoked_at: null,
    last_used_at: null,
    created_by_user_id: 'usr_owner',
    created_at: '2026-08-25T00:00:00Z',
    ...overrides,
  }
}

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

  it('builds the multi-use join link on its own public path', () => {
    assert.equal(
      buildInviteLinkUrl('il_a/b', 'https://artifex.example.com/'),
      'https://artifex.example.com/join?code=il_a%2Fb',
    )
  })
})

describe('invitation and invite-link paths', () => {
  it('nests every action under the resource it acts on', () => {
    assert.equal(
      buildInvitationPath('ws 1', 'inv/1'),
      '/workspaces/ws%201/invitations/inv%2F1',
    )
    assert.equal(buildInviteLinksPath('ws 1'), '/workspaces/ws%201/invite-links')
    assert.equal(
      buildInviteLinkPath('ws 1', 'ilk/1'),
      '/workspaces/ws%201/invite-links/ilk%2F1',
    )
  })
})

describe('invitation funnel', () => {
  it('buckets by status and reads the rate off the decidable ones', () => {
    const funnel = summariseInvitationFunnel([
      makeInvitation({ invitation_id: 'a', status: 'accepted', send_count: 1 }),
      makeInvitation({ invitation_id: 'b', status: 'accepted', send_count: 3 }),
      makeInvitation({ invitation_id: 'c', status: 'pending', send_count: 2 }),
      makeInvitation({ invitation_id: 'd', status: 'expired', send_count: 2 }),
      makeInvitation({ invitation_id: 'e', status: 'revoked', send_count: 2 }),
    ])

    assert.equal(funnel.total, 5)
    assert.equal(funnel.accepted, 2)
    assert.equal(funnel.pending, 1)
    assert.equal(funnel.expired, 1)
    assert.equal(funnel.revoked, 1)
    // 撤销的那条不进分母：2 / (5 - 1)，否则清理旧邀请会把接受率越算越低。
    assert.equal(funnel.acceptanceRate, 0.5)
    assert.equal(funnel.averageSends, 2)
  })

  it('reports zeros instead of NaN on an empty or fully revoked board', () => {
    const empty = summariseInvitationFunnel([])
    assert.equal(empty.acceptanceRate, 0)
    assert.equal(empty.averageSends, 0)

    const allRevoked = summariseInvitationFunnel([
      makeInvitation({ status: 'revoked' }),
    ])
    assert.equal(allRevoked.acceptanceRate, 0)
  })

  it('renders the rate as a whole percentage', () => {
    assert.equal(formatPercentage(0), '0%')
    assert.equal(formatPercentage(0.666), '67%')
    assert.equal(formatPercentage(1), '100%')
  })

  it('offers resend and revoke on everything except an accepted invitation', () => {
    assert.equal(canActOnInvitation(makeInvitation({ status: 'pending' })), true)
    assert.equal(canActOnInvitation(makeInvitation({ status: 'expired' })), true)
    assert.equal(canActOnInvitation(makeInvitation({ status: 'revoked' })), true)
    assert.equal(canActOnInvitation(makeInvitation({ status: 'accepted' })), false)
  })
})

describe('batch invitation input', () => {
  it('accepts whatever separators a pasted column carries', () => {
    assert.deepEqual(
      parseEmailList('a@x.com, b@x.com;\nc@x.com  d@x.com,'),
      ['a@x.com', 'b@x.com', 'c@x.com', 'd@x.com'],
    )
  })

  it('drops case-insensitive duplicates before they reach the server', () => {
    assert.deepEqual(parseEmailList('A@x.com\na@x.com'), ['A@x.com'])
  })

  it('rejects an empty list, a malformed address and an oversized batch', () => {
    assert.deepEqual(validateBatchInviteForm('   ', 'analyst'), {
      ok: false,
      errors: { emails: '请至少填写一个受邀人邮箱' },
    })

    const malformed = validateBatchInviteForm('a@x.com\nnot-an-email', 'analyst')
    assert.equal(malformed.ok, false)
    assert.match(
      malformed.ok ? '' : (malformed.errors.emails ?? ''),
      /not-an-email/,
    )

    const emails = Array.from(
      { length: INVITE_BATCH_MAX_EMAILS + 1 },
      (_unused, index) => `person${index}@x.com`,
    ).join('\n')
    const oversized = validateBatchInviteForm(emails, 'analyst')
    assert.equal(oversized.ok, false)
    assert.match(
      oversized.ok ? '' : (oversized.errors.emails ?? ''),
      new RegExp(String(INVITE_BATCH_MAX_EMAILS)),
    )
  })

  it('passes the deduplicated list through when everything is valid', () => {
    assert.deepEqual(validateBatchInviteForm('a@x.com b@x.com', 'viewer'), {
      ok: true,
      value: { emails: ['a@x.com', 'b@x.com'], role: 'viewer' },
    })
  })
})

describe('invite links', () => {
  it('never offers a role that can administer the workspace', () => {
    assert.deepEqual(inviteLinkRoles, [
      'data_manager',
      'reviewer',
      'analyst',
      'viewer',
    ])
    assert.equal(inviteLinkRoles.includes('admin' as never), false)
  })

  it('reads usage against the cap, or says it has none', () => {
    assert.equal(
      describeInviteLinkUsage(makeInviteLink({ used_count: 3 })),
      '3 次 / 不限',
    )
    assert.equal(
      describeInviteLinkUsage(makeInviteLink({ used_count: 3, max_uses: 10 })),
      '3 次 / 10',
    )
  })

  it('stops offering rotation once the code is revoked', () => {
    assert.equal(canRotateInviteLink(makeInviteLink()), true)
    assert.equal(
      canRotateInviteLink(makeInviteLink({ status: 'exhausted' })),
      true,
    )
    assert.equal(canRotateInviteLink(makeInviteLink({ status: 'revoked' })), false)
  })

  it('requires a label and keeps the quota inside the server range', () => {
    assert.deepEqual(validateInviteLinkForm('  ', '', '', ''), {
      ok: false,
      errors: { label: '请填写用途标签', role: '请选择加入角色' },
    })

    for (const quota of ['0', '1001', '2.5', 'abc']) {
      const result = validateInviteLinkForm('秋招', 'viewer', quota, '')
      assert.equal(result.ok, false, quota)
      assert.equal(
        result.ok ? '' : result.errors.maxUses,
        '可用次数需为 1–1000 的整数，留空表示不限',
      )
    }

    const past = validateInviteLinkForm('秋招', 'viewer', '', '2000-01-01T00:00')
    assert.equal(past.ok, false)
    assert.equal(
      past.ok ? '' : past.errors.expiresAt,
      '过期时间必须晚于当前时间',
    )
  })

  it('omits blank optional fields rather than sending nulls', () => {
    assert.deepEqual(validateInviteLinkForm(' 秋招宣讲 ', 'viewer', '', ''), {
      ok: true,
      value: { label: '秋招宣讲', role: 'viewer' },
    })

    const future = new Date(Date.now() + 86_400_000)
    const withQuota = validateInviteLinkForm(
      '秋招宣讲',
      'analyst',
      '25',
      future.toISOString(),
    )
    assert.equal(withQuota.ok, true)
    assert.equal(withQuota.ok ? withQuota.value.max_uses : null, 25)
    assert.equal(
      withQuota.ok ? withQuota.value.expires_at : null,
      future.toISOString(),
    )
  })
})
