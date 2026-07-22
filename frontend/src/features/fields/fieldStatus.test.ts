import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  getOccupationFieldStatusMeta,
  occupationFieldStatusOrder,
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

  it('describes review and rejection states from the shared workflow', () => {
    assert.deepEqual(getOccupationFieldStatusMeta('needs_review'), {
      label: '待审核',
      tone: 'needs-review',
      scope: '已进入统一审核队列，等待审核结论',
    })
    assert.deepEqual(getOccupationFieldStatusMeta('rejected'), {
      label: '已驳回',
      tone: 'rejected',
      scope: '审核未通过，修改后将回到草稿',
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
})
