import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, it } from 'node:test'

import type { WorkspaceRole } from './api.ts'
import {
  describeMissingPermission,
  permissionRoles,
  roleHasPermission,
  workspaceRoleLabels,
  workspaceRoles,
  type Permission,
} from './permissions.ts'

const backendMatrixPath = fileURLToPath(
  new URL(
    '../../../../backend/src/artifex/identity/permissions.py',
    import.meta.url,
  ),
)

type BackendMatrix = Map<string, Set<string>>

/**
 * Reads the authoritative matrix out of the backend source so this mirror
 * cannot silently drift. The parser is deliberately narrow: it understands the
 * two enums, the three shared role aliases and the `PERMISSION_ROLES` literal.
 * Anything it fails to recognise raises instead of quietly passing.
 */
function parseBackendMatrix(source: string): BackendMatrix {
  const enumValues = (className: string): Map<string, string> => {
    const block = new RegExp(
      `class ${className}\\(StrEnum\\):\\n((?: {4}[A-Z_]+ = "[^"]+"\\n)+)`,
    ).exec(source)
    assert.ok(block, `未能在后端源码中找到 ${className} 枚举`)
    const values = new Map<string, string>()
    for (const [, member, value] of block[1].matchAll(
      / {4}([A-Z_]+) = "([^"]+)"/g,
    )) {
      values.set(member, value)
    }
    return values
  }

  const roles = enumValues('WorkspaceRole')
  const permissions = enumValues('Permission')

  const readRoleSet = (expression: string): Set<string> => {
    const members = [...expression.matchAll(/WorkspaceRole\.([A-Z_]+)/g)].map(
      ([, member]) => {
        const value = roles.get(member)
        assert.ok(value, `后端引用了未知角色 WorkspaceRole.${member}`)
        return value
      },
    )
    return new Set(members)
  }

  const aliases = new Map<string, Set<string>>()
  aliases.set('_ALL_ROLES', new Set(roles.values()))
  for (const name of ['_OWNER_ADMIN', '_DATA_EDITORS']) {
    const block = new RegExp(
      `^${name} = frozenset\\(([\\s\\S]*?)\\)\\n`,
      'm',
    ).exec(source)
    assert.ok(block, `未能在后端源码中找到别名 ${name}`)
    aliases.set(name, readRoleSet(block[1]))
  }

  const matrixBlock = /^PERMISSION_ROLES[^=]*= \{\n([\s\S]*?)\n\}\n/m.exec(source)
  assert.ok(matrixBlock, '未能在后端源码中找到 PERMISSION_ROLES')

  const matrix: BackendMatrix = new Map()
  const entryPattern =
    /Permission\.([A-Z_]+): (_[A-Z_]+|frozenset\([\s\S]*?\)),\n/g
  // The closing brace consumed the final newline, so restore it for the parser.
  const entries = `${matrixBlock[1]}\n`
  for (const [, member, expression] of entries.matchAll(entryPattern)) {
    const permission = permissions.get(member)
    assert.ok(permission, `后端引用了未知权限 Permission.${member}`)
    matrix.set(
      permission,
      aliases.get(expression) ?? readRoleSet(expression),
    )
  }

  assert.equal(
    matrix.size,
    permissions.size,
    '解析到的权限条目数与后端 Permission 枚举不一致',
  )
  return matrix
}

describe('workspace permission matrix', () => {
  it('mirrors the backend PERMISSION_ROLES table exactly', (t) => {
    if (!existsSync(backendMatrixPath)) {
      t.skip('后端源码不在此检出中，跳过矩阵一致性校验')
      return
    }

    const backend = parseBackendMatrix(
      // The checkout may use CRLF on Windows; the parser expects bare newlines.
      readFileSync(backendMatrixPath, 'utf8').replace(/\r\n/g, '\n'),
    )

    assert.deepEqual(
      [...backend.keys()].sort(),
      Object.keys(permissionRoles).sort(),
      '前端权限列表与后端 Permission 枚举不一致',
    )

    for (const [permission, expected] of backend) {
      assert.deepEqual(
        [...permissionRoles[permission as Permission]].sort(),
        [...expected].sort(),
        `权限 ${permission} 的角色集合与后端不一致`,
      )
    }
  })

  it('covers every workspace role with a label', () => {
    assert.deepEqual(
      [...workspaceRoles].sort(),
      Object.keys(workspaceRoleLabels).sort(),
    )
  })

  it('denies every permission when no workspace is selected', () => {
    for (const permission of Object.keys(permissionRoles) as Permission[]) {
      assert.equal(roleHasPermission(null, permission), false, permission)
      assert.equal(roleHasPermission(undefined, permission), false, permission)
    }
  })

  it('grants read permissions to every role and restricts owner-only ones', () => {
    for (const role of workspaceRoles) {
      assert.equal(roleHasPermission(role, 'catalog.read'), true, role)
      assert.equal(roleHasPermission(role, 'data.read'), true, role)
      assert.equal(roleHasPermission(role, 'workspace.read'), true, role)
    }

    const nonOwners: WorkspaceRole[] = [
      'admin',
      'data_manager',
      'reviewer',
      'analyst',
      'viewer',
    ]
    for (const role of nonOwners) {
      assert.equal(roleHasPermission(role, 'workspace.delete'), false, role)
      assert.equal(roleHasPermission(role, 'workspace.transfer'), false, role)
    }
    assert.equal(roleHasPermission('owner', 'workspace.delete'), true)
    assert.equal(roleHasPermission('owner', 'workspace.transfer'), true)
  })

  it('grants reviewer agent.run only when the workspace exception is enabled', () => {
    assert.equal(roleHasPermission('reviewer', 'analysis.run'), true)
    assert.equal(roleHasPermission('reviewer', 'agent.run'), false)
    assert.equal(
      roleHasPermission('reviewer', 'agent.run', {
        reviewerCanRunAgent: true,
      }),
      true,
    )
    assert.equal(
      roleHasPermission('reviewer', 'agent.configure', {
        reviewerCanRunAgent: true,
      }),
      false,
    )
    assert.equal(
      roleHasPermission('viewer', 'agent.run', {
        reviewerCanRunAgent: true,
      }),
      false,
    )
    assert.equal(roleHasPermission('analyst', 'agent.run'), true)
    assert.equal(roleHasPermission('viewer', 'analysis.run'), false)
  })

  it('names the allowed roles when explaining a denial', () => {
    assert.equal(
      describeMissingPermission('audit.read'),
      '当前角色没有该权限，仅 所有者、管理员 可执行此操作。',
    )
    // 英文分支同样要说清是哪些角色，而不是退化成裸权限串
    assert.equal(
      describeMissingPermission('audit.read', true),
      'Your current role does not have this permission; only Owner, Admin can perform this action.',
    )
  })
})
