import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  isGraphViewQueryEmpty,
  looksLikeGraphElementId,
  parseGraphViewQuery,
  serializeGraphViewQuery,
  withGraphViewQuery,
} from './graphRouteQuery.ts'

describe('graph view query codec', () => {
  it('round-trips every parameter in a stable key order', () => {
    const query = {
      view: 'table' as const,
      color: 'tech' as const,
      pivot: 'job_1',
      hops: 3 as const,
      sel: 'skill_1',
      kinds: ['Job', 'Skill'],
      rels: ['REQUIRES'],
      cat: ['language'],
      lvl: ['senior'],
      q: 'rust',
      jobq: 'platform',
    }
    const search = serializeGraphViewQuery(query)

    assert.equal(
      search,
      'view=table&color=tech&pivot=job_1&hops=3&sel=skill_1'
      + '&kinds=Job%2CSkill&rels=REQUIRES&cat=language&lvl=senior&q=rust&jobq=platform',
    )
    assert.deepEqual(parseGraphViewQuery(`?${search}`), query)
    // 往返必须字符串级稳定，否则 WorkbenchRoute 的 replaceState 对账会每帧重写地址栏。
    assert.equal(serializeGraphViewQuery(parseGraphViewQuery(`?${search}`)), search)
  })

  it('treats an unknown value as absent rather than as a broken link', () => {
    // 分享出去的链接不该因为对方版本旧了一个枚举值就整页 404。
    assert.deepEqual(
      parseGraphViewQuery('?view=timeline&color=rainbow&hops=7'),
      {},
    )
    assert.ok(isGraphViewQueryEmpty(parseGraphViewQuery('?view=timeline')))
    assert.ok(isGraphViewQueryEmpty(undefined))
  })

  it('drops Neo4j element ids from pivot and sel on both sides', () => {
    const elementId = '4:9f0f6f52-4a5c-4a5f-9b3e-2f0f6f52d3a1:1234'
    assert.ok(looksLikeGraphElementId(elementId))
    assert.ok(looksLikeGraphElementId('9f0f6f52-4a5c-4a5f-9b3e-2f0f6f52d3a1:7'))
    // 业务 ID 不能被误伤。
    assert.equal(looksLikeGraphElementId('job_1'), false)
    assert.equal(looksLikeGraphElementId('人工智能/AI'), false)

    assert.deepEqual(parseGraphViewQuery(`?pivot=${elementId}&sel=job_2`), {
      sel: 'job_2',
    })
    assert.equal(
      serializeGraphViewQuery({ pivot: elementId, sel: 'job_2' }),
      'sel=job_2',
    )
  })

  it('normalizes list parameters so equal states serialize identically', () => {
    assert.deepEqual(parseGraphViewQuery('?kinds=Job,%20Job%20,,Skill'), {
      kinds: ['Job', 'Skill'],
    })
    assert.equal(serializeGraphViewQuery({ kinds: [' ', ''] }), 'kinds=')
    assert.equal(serializeGraphViewQuery({ q: '   ' }), '')
  })

  it('patches a query without leaving empty keys behind', () => {
    const base = parseGraphViewQuery('?view=table&pivot=job_1&hops=2')

    assert.deepEqual(withGraphViewQuery(base, { pivot: undefined }), {
      view: 'table',
      hops: 2,
    })
    assert.deepEqual(withGraphViewQuery(base, { kinds: [] }), {
      view: 'table',
      pivot: 'job_1',
      hops: 2,
      kinds: [],
    })
    assert.deepEqual(withGraphViewQuery(base, { view: 'graph', sel: 'skill_9' }), {
      view: 'graph',
      pivot: 'job_1',
      hops: 2,
      sel: 'skill_9',
    })
  })
})
