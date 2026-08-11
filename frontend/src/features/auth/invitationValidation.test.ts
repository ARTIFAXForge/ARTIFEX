import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  INVITATION_DISPLAY_NAME_MAX_LENGTH,
  INVITATION_PASSWORD_MAX_LENGTH,
  INVITATION_PASSWORD_MIN_LENGTH,
  INVITATION_TOKEN_MAX_LENGTH,
  INVITATION_TOKEN_MIN_LENGTH,
  consumeInvitationTokenFromLocation,
  hasInvitationValidationErrors,
  validateInvitationAcceptInput,
} from './invitationValidation.ts'

const validInput = {
  token: 't'.repeat(INVITATION_TOKEN_MIN_LENGTH),
  display_name: '受邀成员',
  password: 'a-secure-password',
  passwordConfirmation: 'a-secure-password',
}

describe('invitation acceptance validation', () => {
  it('accepts contract-compliant input and trims names for length checks', () => {
    assert.deepEqual(
      validateInvitationAcceptInput({
        ...validInput,
        display_name: '  受邀成员  ',
      }),
      {},
    )
  })

  it('accepts every inclusive lower and upper contract boundary', () => {
    assert.deepEqual(
      validateInvitationAcceptInput({
        token: 't'.repeat(INVITATION_TOKEN_MAX_LENGTH),
        display_name: '名'.repeat(INVITATION_DISPLAY_NAME_MAX_LENGTH),
        password: 'x'.repeat(INVITATION_PASSWORD_MIN_LENGTH),
        passwordConfirmation: 'x'.repeat(INVITATION_PASSWORD_MIN_LENGTH),
      }),
      {},
    )
    assert.deepEqual(
      validateInvitationAcceptInput({
        token: 't'.repeat(INVITATION_TOKEN_MIN_LENGTH),
        display_name: '成员',
        password: 'x'.repeat(INVITATION_PASSWORD_MAX_LENGTH),
        passwordConfirmation: 'x'.repeat(INVITATION_PASSWORD_MAX_LENGTH),
      }),
      {},
    )
  })

  it('enforces the invitation token bounds without exposing the token', () => {
    const tooShort = validateInvitationAcceptInput({
      ...validInput,
      token: 't'.repeat(INVITATION_TOKEN_MIN_LENGTH - 1),
    })
    const tooLong = validateInvitationAcceptInput({
      ...validInput,
      token: 't'.repeat(INVITATION_TOKEN_MAX_LENGTH + 1),
    })

    assert.equal(
      tooShort.token,
      '邀请链接无效，请向管理员获取新的邀请。',
    )
    assert.equal(tooLong.token, tooShort.token)
  })

  it('rejects whitespace-only and overlong display names', () => {
    assert.equal(
      validateInvitationAcceptInput({
        ...validInput,
        display_name: ' \t\n ',
      }).display_name,
      '请输入显示名称。',
    )
    assert.equal(
      validateInvitationAcceptInput({
        ...validInput,
        display_name: ` ${'名'.repeat(INVITATION_DISPLAY_NAME_MAX_LENGTH + 1)} `,
      }).display_name,
      `显示名称不能超过 ${INVITATION_DISPLAY_NAME_MAX_LENGTH} 个字符。`,
    )
  })

  it('enforces password bounds and confirmation', () => {
    assert.deepEqual(
      validateInvitationAcceptInput({
        ...validInput,
        password: 'x'.repeat(INVITATION_PASSWORD_MIN_LENGTH - 1),
        passwordConfirmation: 'different',
      }),
      {
        password: `密码至少需要 ${INVITATION_PASSWORD_MIN_LENGTH} 个字符。`,
        passwordConfirmation: '两次输入的密码不一致。',
      },
    )

    const overlongPassword = 'x'.repeat(INVITATION_PASSWORD_MAX_LENGTH + 1)
    const errors = validateInvitationAcceptInput({
      ...validInput,
      password: overlongPassword,
      passwordConfirmation: overlongPassword,
    })

    assert.equal(
      errors.password,
      `密码不能超过 ${INVITATION_PASSWORD_MAX_LENGTH} 个字符。`,
    )
    assert.equal(
      errors.passwordConfirmation,
      `确认密码不能超过 ${INVITATION_PASSWORD_MAX_LENGTH} 个字符。`,
    )
    assert.equal(hasInvitationValidationErrors(errors), true)
  })
})

describe('invitation token URL consumption', () => {
  it('returns the token and removes every token query parameter', () => {
    assert.deepEqual(
      consumeInvitationTokenFromLocation({
        pathname: '/accept-invitation',
        search: '?source=email&token=secret-token&token=ignored-token&lang=zh-CN',
        hash: '#join',
      }),
      {
        token: 'secret-token',
        sanitizedHref: '/accept-invitation?source=email&lang=zh-CN#join',
        changed: true,
      },
    )
  })

  it('decodes an encoded token and leaves no empty query marker', () => {
    assert.deepEqual(
      consumeInvitationTokenFromLocation({
        pathname: '/accept-invitation',
        search: '?token=a%2Fb%3Dc',
        hash: '',
      }),
      {
        token: 'a/b=c',
        sanitizedHref: '/accept-invitation',
        changed: true,
      },
    )
  })

  it('preserves an address that has no invitation token', () => {
    assert.deepEqual(
      consumeInvitationTokenFromLocation({
        pathname: '/accept-invitation',
        search: '?source=admin',
        hash: '#join',
      }),
      {
        token: null,
        sanitizedHref: '/accept-invitation?source=admin#join',
        changed: false,
      },
    )
  })
})
