import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  maxBatchImportItems,
  parseJobPostingsBatch,
} from './batchImport.ts'

describe('parseJobPostingsBatch', () => {
  it('accepts an array and normalizes the raw JD plus optional fields', () => {
    const result = parseJobPostingsBatch(
      JSON.stringify([
        {
          external_id: 'source-job-1',
          raw_jd: '  岗位职责  ',
          company: '  示例公司  ',
          url: 'https://example.com/jobs/1',
          published_at: '2026-07-20T09:00:00+08:00',
        },
      ]),
    )

    assert.deepEqual(result.issues, [])
    assert.deepEqual(result.items, [
      {
        external_id: 'source-job-1',
        raw_jd: '岗位职责',
        company: '示例公司',
        url: 'https://example.com/jobs/1',
        published_at: '2026-07-20T01:00:00.000Z',
      },
    ])
  })

  it('accepts an object with items and generates missing external IDs', () => {
    const result = parseJobPostingsBatch(
      JSON.stringify({
        items: [
          { raw_jd: '职责 A' },
          { raw_jd: '职责 B' },
        ],
      }),
    )

    assert.deepEqual(result.issues, [])
    assert.equal(result.items.length, 2)
    assert.match(result.items[0]?.external_id ?? '', /^jd_\d+$/)
    assert.match(result.items[1]?.external_id ?? '', /^jd_\d+$/)
    assert.notEqual(result.items[0]?.external_id, result.items[1]?.external_id)
    assert.equal(result.items[0]?.url, null)
    assert.equal(result.items[0]?.published_at, null)
    assert.equal(result.items[0]?.company, null)
  })

  it('rejects duplicate supplied external IDs', () => {
    const result = parseJobPostingsBatch(
      JSON.stringify([
        { external_id: 'duplicate', raw_jd: '职责 A' },
        { external_id: 'duplicate', raw_jd: '职责 B' },
      ]),
    )

    assert.equal(result.items.length, 1)
    assert.match(result.issues[0] ?? '', /导入标识.*重复/)
  })

  it('reports invalid JSON and invalid row fields without submitting partial rows', () => {
    assert.deepEqual(parseJobPostingsBatch('{').issues, [
      '数据文件格式错误',
    ])

    const result = parseJobPostingsBatch(
      JSON.stringify([
        {
          raw_jd: '',
          url: 'file:///tmp/job',
          published_at: 'not-a-date',
        },
      ]),
    )

    assert.equal(result.items.length, 0)
    assert.equal(result.issues.length, 3)
  })

  it('rejects a batch larger than the server limit before anything is submitted', () => {
    const rows = Array.from({ length: maxBatchImportItems + 1 }, (_, index) => ({
      raw_jd: `岗位描述 ${index}`,
    }))

    const result = parseJobPostingsBatch(JSON.stringify(rows))

    assert.equal(result.items.length, 0)
    assert.equal(result.issues.length, 1)
    assert.match(result.issues[0] ?? '', /最多 20 条/)
  })
})
