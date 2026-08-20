import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { validateOccupationFieldForm } from './fieldForm.ts'

describe('occupation field form validation', () => {
  it('normalizes a valid published creation payload', () => {
    assert.deepEqual(
      validateOccupationFieldForm('create', {
        code: ' cyber_security ',
        displayName: ' 网络安全 ',
        description: ' 网络攻防和安全工程 ',
      }),
      {
        valid: true,
        errors: {},
        input: {
          code: 'cyber_security',
          display_name: '网络安全',
          description: '网络攻防和安全工程',
        },
      },
    )
  })

  it('rejects codes outside the backend pattern', () => {
    const result = validateOccupationFieldForm('create', {
      code: 'Cyber-Security',
      displayName: '网络安全',
      description: '',
    })

    assert.equal(result.valid, false)
    assert.match(result.errors.code ?? '', /小写字母/)
  })

  it('requires a code and display name and enforces the name limit', () => {
    const emptyResult = validateOccupationFieldForm('create', {
      code: '  ',
      displayName: '',
      description: '',
    })
    const longNameResult = validateOccupationFieldForm('edit', {
      code: 'artificial_intelligence',
      displayName: '领'.repeat(101),
      description: '',
    })

    assert.equal(emptyResult.valid, false)
    assert.match(emptyResult.errors.code ?? '', /请输入/)
    assert.match(emptyResult.errors.displayName ?? '', /请输入/)
    assert.equal(longNameResult.valid, false)
    assert.match(longNameResult.errors.displayName ?? '', /100/)
  })

  it('omits an empty optional description when creating a published field', () => {
    assert.deepEqual(
      validateOccupationFieldForm('create', {
        code: 'data_engineering',
        displayName: '数据工程',
        description: ' ',
      }),
      {
        valid: true,
        errors: {},
        input: {
          code: 'data_engineering',
          display_name: '数据工程',
        },
      },
    )
  })

  it('allows editing to clear a description with null', () => {
    assert.deepEqual(
      validateOccupationFieldForm('edit', {
        code: 'artificial_intelligence',
        displayName: '人工智能',
        description: '   ',
      }),
      {
        valid: true,
        errors: {},
        input: {
          display_name: '人工智能',
          description: null,
        },
      },
    )
  })
})
