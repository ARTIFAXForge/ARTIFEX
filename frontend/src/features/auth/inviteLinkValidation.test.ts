import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  INVITE_LINK_CODE_MIN_LENGTH,
  consumeInviteLinkCodeFromLocation,
  hasInviteLinkValidationErrors,
  validateInviteLinkJoinInput,
  type InviteLinkJoinFormInput,
} from './inviteLinkValidation.ts'

const VALID_CODE = 'c'.repeat(INVITE_LINK_CODE_MIN_LENGTH)
const VALID_PASSWORD = 'a-secure-password'

function makeInput(
  overrides: Partial<InviteLinkJoinFormInput> = {},
): InviteLinkJoinFormInput {
  return {
    code: VALID_CODE,
    email: 'newcomer@example.com',
    display_name: '新同学',
    password: VALID_PASSWORD,
    passwordConfirmation: VALID_PASSWORD,
    ...overrides,
  }
}

describe('invite link join validation', () => {
  it('accepts a complete form', () => {
    assert.equal(hasInviteLinkValidationErrors(validateInviteLinkJoinInput(makeInput())), false)
  })

  it('treats a short or missing code as an unusable link rather than a field typo', () => {
    const errors = validateInviteLinkJoinInput(makeInput({ code: 'too-short' }))
    assert.equal(errors.code, '邀请链接无效，请向管理员获取新的链接。')
  })

  it('requires an email, unlike the email-bound invitation form', () => {
    assert.equal(
      validateInviteLinkJoinInput(makeInput({ email: '   ' })).email,
      '请输入邮箱。',
    )
    assert.equal(
      validateInviteLinkJoinInput(makeInput({ email: 'not-an-email' })).email,
      '邮箱格式不正确。',
    )
  })

  it('holds the password to the same length and confirmation rules', () => {
    assert.match(
      validateInviteLinkJoinInput(makeInput({ password: 'short', passwordConfirmation: 'short' }))
        .password ?? '',
      /至少需要/,
    )
    assert.equal(
      validateInviteLinkJoinInput(makeInput({ passwordConfirmation: 'other-password-x' }))
        .passwordConfirmation,
      '两次输入的密码不一致。',
    )
  })

  it('rejects a blank display name', () => {
    assert.equal(
      validateInviteLinkJoinInput(makeInput({ display_name: '   ' })).display_name,
      '请输入显示名称。',
    )
  })
})

describe('invite link code in the address bar', () => {
  it('reads the code once and strips it from the href', () => {
    const consumed = consumeInviteLinkCodeFromLocation({
      pathname: '/join',
      search: '?code=il_secret&from=wechat',
      hash: '#top',
    })

    assert.equal(consumed.code, 'il_secret')
    assert.equal(consumed.changed, true)
    // 其余查询参数要留住：来源标记对拉新归因有用，被顺手抹掉就没了。
    assert.equal(consumed.sanitizedHref, '/join?from=wechat#top')
  })

  it('leaves an href without a code untouched', () => {
    const consumed = consumeInviteLinkCodeFromLocation({
      pathname: '/join',
      search: '?from=wechat',
      hash: '',
    })

    assert.equal(consumed.code, null)
    assert.equal(consumed.changed, false)
    assert.equal(consumed.sanitizedHref, '/join?from=wechat')
  })

  it('drops the query string entirely when the code was its only parameter', () => {
    const consumed = consumeInviteLinkCodeFromLocation({
      pathname: '/join',
      search: '?code=il_secret',
      hash: '',
    })

    assert.equal(consumed.sanitizedHref, '/join')
  })
})
