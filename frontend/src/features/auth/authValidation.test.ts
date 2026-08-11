import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  AUTH_NAME_MAX_LENGTH,
  AUTH_PASSWORD_MAX_LENGTH,
  hasValidationErrors,
  validateBootstrapInput,
  validateLoginInput,
} from './authValidation.ts'

describe('login validation', () => {
  it('accepts a normalized email and a non-empty password', () => {
    assert.deepEqual(
      validateLoginInput({
        email: ' owner@example.com ',
        password: 'secret',
      }),
      {},
    )
  })

  it('reports field-specific email and password errors', () => {
    assert.deepEqual(
      validateLoginInput({ email: 'not-an-email', password: '' }),
      {
        email: '请输入有效的邮箱地址。',
        password: '请输入密码。',
      },
    )
    assert.equal(
      validateLoginInput({
        email: 'owner@example.com',
        password: 'x'.repeat(AUTH_PASSWORD_MAX_LENGTH + 1),
      }).password,
      `密码不能超过 ${AUTH_PASSWORD_MAX_LENGTH} 个字符。`,
    )
  })
})

describe('owner bootstrap validation', () => {
  const validInput = {
    email: 'owner@example.com',
    password: 'a-secure-password',
    passwordConfirmation: 'a-secure-password',
    display_name: '管理员',
    organization_name: 'ARTIFEX',
    workspace_name: '岗位研究',
  }

  it('accepts contract-compliant values', () => {
    assert.deepEqual(validateBootstrapInput(validInput), {})
  })

  it('rejects whitespace-only names and a short password', () => {
    const errors = validateBootstrapInput({
      ...validInput,
      display_name: '   ',
      organization_name: '\t',
      workspace_name: '\n',
      password: 'too-short',
      passwordConfirmation: 'different',
    })

    assert.deepEqual(errors, {
      display_name: '请输入显示名称。',
      organization_name: '请输入组织名称。',
      workspace_name: '请输入工作区名称。',
      password: '密码至少需要 15 个字符。',
      passwordConfirmation: '两次输入的密码不一致。',
    })
    assert.equal(hasValidationErrors(errors), true)
  })

  it('enforces the backend name and password upper bounds', () => {
    const errors = validateBootstrapInput({
      ...validInput,
      display_name: '名'.repeat(AUTH_NAME_MAX_LENGTH + 1),
      password: 'x'.repeat(AUTH_PASSWORD_MAX_LENGTH + 1),
      passwordConfirmation: 'x'.repeat(AUTH_PASSWORD_MAX_LENGTH + 1),
    })

    assert.equal(
      errors.display_name,
      `显示名称不能超过 ${AUTH_NAME_MAX_LENGTH} 个字符。`,
    )
    assert.equal(
      errors.password,
      `密码不能超过 ${AUTH_PASSWORD_MAX_LENGTH} 个字符。`,
    )
  })
})
