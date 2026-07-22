import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  buildDataSourceNameMap,
  resolveDataSourceName,
} from './dataSourceNames.ts'

describe('data source name resolution', () => {
  const sourceNames = buildDataSourceNameMap([
    { source_id: 'src_1', name: '示例招聘网站' },
    { source_id: 'src_2', name: '公开岗位数据集' },
  ])

  it('resolves a task source identifier to its display name', () => {
    assert.equal(
      resolveDataSourceName(sourceNames, 'src_1'),
      '示例招聘网站',
    )
  })

  it('returns null when the data source directory has no match', () => {
    assert.equal(resolveDataSourceName(sourceNames, 'src_missing'), null)
  })
})
