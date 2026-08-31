import assert from 'node:assert/strict'
import { describe, it } from 'vitest'

import { ApiRequestError } from '../../api/client.ts'
import { getSkillRequestErrorMessage } from './skillErrors.ts'

describe('skill request error messages', () => {
  it('maps validation failures to the operation that caused them', () => {
    const validationError = new ApiRequestError(400, 'invalid', 'raw validation')

    assert.equal(
      getSkillRequestErrorMessage(validationError, 'archive'),
      '技能归档参数不符合要求',
    )
    assert.equal(
      getSkillRequestErrorMessage(validationError, 'unarchive'),
      '技能归档参数不符合要求',
    )
    assert.equal(
      getSkillRequestErrorMessage(validationError, 'merge'),
      '合并参数不符合要求，请检查保留技能、待合并技能与合并原因',
    )
    assert.equal(
      getSkillRequestErrorMessage(validationError, 'create'),
      '技能信息不符合要求，请检查名称、分类、说明和别名',
    )
  })

  it('distinguishes missing resources for merge and archive operations', () => {
    const missing = new ApiRequestError(404, 'not_found', 'raw missing')

    assert.equal(
      getSkillRequestErrorMessage(missing, 'archive'),
      '没有找到请求的技能资源，请刷新列表后重试',
    )
    assert.equal(
      getSkillRequestErrorMessage(missing, 'merge'),
      '未找到保留技能或待合并技能，请刷新列表后核对',
    )
    assert.equal(
      getSkillRequestErrorMessage(missing, 'list'),
      '没有找到请求的技能资源',
    )
  })

  it('distinguishes conflict recovery by operation', () => {
    const conflict = new ApiRequestError(409, 'conflict', 'raw conflict')

    assert.equal(
      getSkillRequestErrorMessage(conflict, 'unarchive'),
      '技能当前状态不允许该归档操作，请刷新列表后重试',
    )
    assert.equal(
      getSkillRequestErrorMessage(conflict, 'create'),
      '技能名称或别名已被占用，请使用其他名称或移除冲突别名',
    )
    assert.equal(
      getSkillRequestErrorMessage(conflict, 'merge'),
      '技能当前状态、别名或关系存在冲突，暂时无法完成合并',
    )
  })

  it('preserves actionable generic errors and labels unknown failures', () => {
    assert.equal(
      getSkillRequestErrorMessage(
        new ApiRequestError(503, 'unavailable', '服务正在维护'),
        'list',
      ),
      '服务正在维护',
    )
    assert.equal(
      getSkillRequestErrorMessage(new TypeError('fetch failed'), 'list'),
      '技能服务暂不可用，请稍后重试',
    )
    assert.equal(
      getSkillRequestErrorMessage(new Error('明确失败原因'), 'merge'),
      '明确失败原因',
    )
    assert.equal(
      getSkillRequestErrorMessage({ unexpected: true }, 'create'),
      '创建技能时发生未知错误',
    )
  })
})
