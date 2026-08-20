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
      'draft',
      'needs_review',
      'approved',
      'rejected',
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

  it('labels retired workflow states as historical compatibility data', () => {
    assert.deepEqual(getOccupationFieldStatusMeta('needs_review'), {
      label: '待审核',
      tone: 'needs-review',
      scope: '历史兼容状态；当前流程不再创建审核队列',
    })
    assert.deepEqual(getOccupationFieldStatusMeta('rejected'), {
      label: '已驳回',
      tone: 'rejected',
      scope: '历史兼容状态；保存修改后由服务端直接发布',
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
      Object.freeze({ code: 'beta', status: 'draft' }),
      Object.freeze({ code: 'alpha', status: 'published' }),
      Object.freeze({ code: 'future', status: 'future_stage' }),
      Object.freeze({ code: 'review', status: 'needs_review' }),
      Object.freeze({ code: 'approved', status: 'approved' }),
      Object.freeze({ code: 'rejected', status: 'rejected' }),
      Object.freeze({ code: 'archived', status: 'archived' }),
    ])

    const sorted = sortFieldsByLifecycle(fields)

    assert.deepEqual(
      sorted.map((field) => field.code),
      [
        'beta',
        'review',
        'approved',
        'rejected',
        'alpha',
        'zeta',
        'archived',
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
        'review',
        'approved',
        'rejected',
        'archived',
      ],
    )
  })
})
