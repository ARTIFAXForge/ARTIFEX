import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  SSO_BINDING_PENDING_MAX_AGE_MS,
  SSO_BINDING_PENDING_STORAGE_KEY,
  consumeSSOBindingCallback,
  isSSOBindingCallback,
  resolveSSOBindingAuthorizationUrl,
  validateCreateOrganization,
  writePendingSSOBinding,
} from './accountApi.ts'

function memoryStorage() {
  const values = new Map<string, string>()
  return {
    getItem(key: string) {
      return values.get(key) ?? null
    },
    setItem(key: string, value: string) {
      values.set(key, value)
    },
    removeItem(key: string) {
      values.delete(key)
    },
  }
}

describe('organization creation validation', () => {
  it('trims both required names into the exact API payload', () => {
    assert.deepEqual(
      validateCreateOrganization({
        organizationName: '  智能制造研究院  ',
        workspaceName: '  岗位研究  ',
      }),
      {
        valid: true,
        input: {
          organization_name: '智能制造研究院',
          workspace_name: '岗位研究',
        },
        errors: {},
      },
    )
  })

  it('rejects blank names and values longer than 200 characters', () => {
    const blank = validateCreateOrganization({
      organizationName: '  ',
      workspaceName: '\n',
    })
    assert.equal(blank.valid, false)
    if (!blank.valid) {
      assert.deepEqual(Object.keys(blank.errors).sort(), [
        'organizationName',
        'workspaceName',
      ])
    }

    const tooLong = validateCreateOrganization({
      organizationName: '组'.repeat(201),
      workspaceName: '工'.repeat(201),
    })
    assert.equal(tooLong.valid, false)
    if (!tooLong.valid) {
      assert.match(tooLong.errors.organizationName ?? '', /200/)
      assert.match(tooLong.errors.workspaceName ?? '', /200/)
    }
  })
})

describe('SSO binding authorization', () => {
  const authorization = {
    provider: 'wechat' as const,
    operation: 'bind' as const,
    authorization_url: 'https://open.weixin.qq.com/connect/qrconnect',
    expires_at: '2026-08-10T12:15:00.000Z',
  }

  it('accepts only a matching, unexpired official HTTPS URL', () => {
    assert.equal(
      resolveSSOBindingAuthorizationUrl(
        authorization,
        'wechat',
        Date.parse('2026-08-10T12:00:00.000Z'),
      ),
      authorization.authorization_url,
    )
    assert.throws(() =>
      resolveSSOBindingAuthorizationUrl(authorization, 'feishu'),
    )
    assert.throws(() =>
      resolveSSOBindingAuthorizationUrl({
        ...authorization,
        operation: 'login',
      }, 'wechat'),
    )
    assert.throws(() =>
      resolveSSOBindingAuthorizationUrl(
        authorization,
        'wechat',
        Date.parse('2026-08-10T12:15:00.000Z'),
      ),
    )
  })

  it('rejects HTTP, lookalike hosts, credentials and nonstandard ports', () => {
    for (const authorizationUrl of [
      'http://open.weixin.qq.com/connect/qrconnect',
      'https://open.weixin.qq.com.evil.test/connect/qrconnect',
      'https://user:secret@open.weixin.qq.com/connect/qrconnect',
      'https://open.weixin.qq.com:8443/connect/qrconnect',
      '/connect/qrconnect',
    ]) {
      assert.throws(() =>
        resolveSSOBindingAuthorizationUrl(
          { ...authorization, authorization_url: authorizationUrl },
          'wechat',
          Date.parse('2026-08-10T12:00:00.000Z'),
        ),
      )
    }
  })
})

describe('SSO binding callback routing', () => {
  it('recognizes bind success, clears one-time parameters and preserves others', () => {
    const storage = memoryStorage()
    writePendingSSOBinding(storage, 'feishu', 1_000)

    assert.deepEqual(
      consumeSSOBindingCallback(
        '?source=settings&sso_result=success&operation=bind&provider=feishu',
        storage,
        2_000,
      ),
      {
        feedback: null,
        verificationProvider: 'feishu',
        nextSearch: '?source=settings',
      },
    )
    assert.equal(storage.getItem(SSO_BINDING_PENDING_STORAGE_KEY), null)
  })

  it('uses valid pending metadata to identify a context-free error redirect', () => {
    const storage = memoryStorage()
    writePendingSSOBinding(storage, 'dingtalk', 10_000)

    assert.deepEqual(
      consumeSSOBindingCallback(
        '?tab=account&sso_result=error&error=EXPIRED_SSO_STATE',
        storage,
        11_000,
      ),
      {
        feedback: {
          tone: 'error',
          provider: 'dingtalk',
          message: '绑定请求已过期，请重新发起。',
        },
        verificationProvider: null,
        nextSearch: '?tab=account',
      },
    )
  })

  it('detects a binding callback without consuming pending metadata', () => {
    const storage = memoryStorage()
    writePendingSSOBinding(storage, 'dingtalk', 10_000)

    assert.equal(
      isSSOBindingCallback(
        '?sso_result=error&error=INVALID_SSO_STATE',
        storage,
        11_000,
      ),
      true,
    )
    assert.notEqual(
      storage.getItem(SSO_BINDING_PENDING_STORAGE_KEY),
      null,
    )
    assert.equal(
      isSSOBindingCallback(
        '?sso_result=error&operation=login&error=INVALID_SSO_STATE',
        storage,
        11_000,
      ),
      false,
    )

    assert.equal(
      consumeSSOBindingCallback(
        '?sso_result=error&error=INVALID_SSO_STATE',
        storage,
        11_000,
      )?.feedback.provider,
      'dingtalk',
    )
    assert.equal(storage.getItem(SSO_BINDING_PENDING_STORAGE_KEY), null)
  })

  it('does not trust a forged success callback without matching pending state', () => {
    const storage = memoryStorage()
    const search =
      '?sso_result=success&operation=bind&provider=dingtalk'

    assert.equal(isSSOBindingCallback(search, storage, 11_000), false)
    assert.equal(consumeSSOBindingCallback(search, storage, 11_000), null)

    writePendingSSOBinding(storage, 'wechat', 10_000)
    assert.equal(isSSOBindingCallback(search, storage, 11_000), false)
    assert.equal(consumeSSOBindingCallback(search, storage, 11_000), null)
  })

  it('rejects stale pending errors and leaves unrelated login callbacks alone', () => {
    const staleStorage = memoryStorage()
    writePendingSSOBinding(staleStorage, 'wechat', 1_000)

    assert.equal(
      consumeSSOBindingCallback(
        '?sso_result=error&error=INVALID_SSO_STATE',
        staleStorage,
        1_000 + SSO_BINDING_PENDING_MAX_AGE_MS + 1,
      ),
      null,
    )
    assert.equal(
      staleStorage.getItem(SSO_BINDING_PENDING_STORAGE_KEY),
      null,
    )

    const loginStorage = memoryStorage()
    writePendingSSOBinding(loginStorage, 'wechat', 1_000)
    assert.equal(
      consumeSSOBindingCallback(
        '?sso_result=success&operation=login&provider=wechat',
        loginStorage,
        2_000,
      ),
      null,
    )
    assert.notEqual(
      loginStorage.getItem(SSO_BINDING_PENDING_STORAGE_KEY),
      null,
    )
  })
})
