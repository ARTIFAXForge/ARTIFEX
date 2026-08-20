import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { ApiRequestError } from '../../api/client.ts'
import {
  getExtractionErrorMessage,
  getExtractionMutationErrorKind,
} from './extractionErrors.ts'

describe('extraction request error mapping', () => {
  it('maps revision-required and conflict responses to recoverable actions', () => {
    assert.equal(
      getExtractionMutationErrorKind(
        new ApiRequestError(428, 'EXTRACTION_REVISION_REQUIRED', '缺少版本'),
      ),
      'refresh',
    )
    assert.equal(
      getExtractionMutationErrorKind(
        new ApiRequestError(409, 'EXTRACTION_REVISION_CONFLICT', '版本冲突'),
      ),
      'retry',
    )
    assert.equal(
      getExtractionMutationErrorKind(
        new ApiRequestError(400, 'EXTRACTION_VALIDATION_FAILED', '校验失败'),
      ),
      'other',
    )
  })

  it('does not claim a mutation succeeded after a stale-version conflict', () => {
    assert.equal(
      getExtractionErrorMessage(
        new ApiRequestError(409, 'EXTRACTION_REVISION_CONFLICT', '服务端原文'),
      ),
      '抽取版本已被其他操作更新，本次没有覆盖服务端内容。请刷新后重试。',
    )
    assert.equal(
      getExtractionErrorMessage(
        new ApiRequestError(428, 'EXTRACTION_REVISION_REQUIRED', '缺少版本'),
      ),
      '当前版本号缺失或已过期，请先刷新最新抽取版本后再提交。',
    )
  })
})
