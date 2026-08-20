import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  getOccupationFieldStatusMeta,
  occupationFieldStatusOrder,
  sortFieldsByLifecycle,
} from './fieldStatus.ts'

describe('occupation field status presentation', () => {
  it('keeps the backend lifecycle order', () => {
    assert.deepEqual(occupationFieldStatusOrder, [
      'published',
      'archived',
    ])
  })

  it('describes published fields as active for future extraction', () => {
    assert.deepEqual(getOccupationFieldStatusMeta('published'), {
      label: '已发布',
      tone: 'published',
      scope: '用于后续岗位抽取与领域归类',
    })
  })

  it('describes archived fields as excluded from future work', () => {
    assert.deepEqual(getOccupationFieldStatusMeta('archived'), {
      label: '已归档',
      tone: 'archived',
      scope: '不再用于新任务，仅保留历史引用',
    })
  })

  it('does not silently translate unknown values into a known status', () => {
    assert.deepEqual(getOccupationFieldStatusMeta('superseded'), {
      label: 'superseded',
      tone: 'unknown',
      scope: '未识别的契约状态，请联系后端确认',
    })

    assert.equal(getOccupationFieldStatusMeta('   ').label, '未知状态')
  })

  it('sorts the current page by lifecycle and code without mutating input', () => {
    const fields = Object.freeze([
      Object.freeze({ code: 'zeta', status: 'published' }),
      Object.freeze({ code: 'beta', status: 'archived' }),
      Object.freeze({ code: 'alpha', status: 'published' }),
      Object.freeze({ code: 'future', status: 'future_stage' }),
    ])

    const sorted = sortFieldsByLifecycle(fields)

    assert.deepEqual(
      sorted.map((field) => field.code),
      [
        'alpha',
        'zeta',
        'beta',
        'future',
      ],
    )
    assert.notEqual(sorted, fields)
    assert.deepEqual(
      fields.map((field) => field.code),
      [
        'zeta',
        'beta',
        'alpha',
        'future',
      ],
    )
  })
})
