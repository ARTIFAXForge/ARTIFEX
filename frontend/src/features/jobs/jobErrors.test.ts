import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { ApiRequestError } from '../../api/client.ts'
import { getJobErrorMessage, isJobConflict } from './jobErrors.ts'

describe('job request error mapping', () => {
  it('recognizes both the HTTP conflict and the runtime conflict code', () => {
    assert.equal(
      isJobConflict(new ApiRequestError(409, 'OTHER_CONFLICT', '状态冲突')),
      true,
    )
    assert.equal(
      isJobConflict(new ApiRequestError(400, 'JOB_CONFLICT', '岗位冲突')),
      true,
    )
    assert.equal(isJobConflict(new ApiRequestError(400, 'BAD_REQUEST', '参数错误')), false)
  })

  it('explains a job conflict without implying the update was applied', () => {
    assert.equal(
      getJobErrorMessage(new ApiRequestError(409, 'JOB_CONFLICT', '服务端原文')),
      '岗位状态已发生变化，本次备注没有覆盖服务端内容。请刷新后重试。',
    )
    assert.equal(
      getJobErrorMessage(new ApiRequestError(400, 'BAD_REQUEST', '参数错误')),
      '参数错误（BAD_REQUEST）',
    )
  })
})
