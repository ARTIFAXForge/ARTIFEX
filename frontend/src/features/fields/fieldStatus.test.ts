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

  it('does not silently translate unknown values into a known status', () => {
    assert.deepEqual(getOccupationFieldStatusMeta('needs_review'), {
      label: 'needs_review',
      tone: 'unknown',
      scope: '未识别的契约状态，请联系后端确认',
    })
  })
})
