import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { parseJobPostingsBatch } from './batchImport.ts'

describe('parseJobPostingsBatch', () => {
  it('accepts an array and normalizes optional fields', () => {
    const result = parseJobPostingsBatch(
      JSON.stringify([
        {
          external_id: 'source-job-1',
          title: '  AI 应用工程师  ',
          raw_text: '  岗位职责  ',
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
        title: 'AI 应用工程师',
        raw_text: '岗位职责',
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
          { title: '岗位 A', raw_text: '职责 A' },
          { title: '岗位 B', raw_text: '职责 B' },
        ],
      }),
    )

    assert.deepEqual(result.issues, [])
    assert.equal(result.items.length, 2)
    assert.match(result.items[0]?.external_id ?? '', /^jd_\d+$/)
    assert.match(result.items[1]?.external_id ?? '', /^jd_\d+$/)
    assert.notEqual(result.items[0]?.external_id, result.items[1]?.external_id)
  })

  it('rejects duplicate supplied external IDs', () => {
    const result = parseJobPostingsBatch(
      JSON.stringify([
        { external_id: 'duplicate', title: '岗位 A', raw_text: '职责 A' },
        { external_id: 'duplicate', title: '岗位 B', raw_text: '职责 B' },
      ]),
    )

    assert.equal(result.items.length, 1)
    assert.match(result.issues[0] ?? '', /external_id.*重复/)
  })

  it('reports invalid JSON and invalid row fields without submitting partial rows', () => {
    assert.deepEqual(parseJobPostingsBatch('{').issues, [
      'JSON 格式错误，请检查引号、逗号和括号',
    ])

    const result = parseJobPostingsBatch(
      JSON.stringify([
        {
          title: '',
          raw_text: '职责',
          url: 'file:///tmp/job',
          published_at: 'not-a-date',
        },
      ]),
    )

    assert.equal(result.items.length, 0)
    assert.equal(result.issues.length, 3)
  })
})
