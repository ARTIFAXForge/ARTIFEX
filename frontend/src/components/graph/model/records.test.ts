import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  nodeIdentifierKeysByKind,
  readCount,
  readNumber,
  readScalarText,
  readString,
  readStringList,
  resolveNodeIdentifier,
} from './records.ts'
import { graphNodeKinds, type GraphViewNode } from './graphTypes.ts'
import type { JsonObject } from './graphTypes.ts'

function viewNode(
  kind: GraphViewNode['kind'],
  properties: JsonObject,
): GraphViewNode {
  return {
    id: `element-${kind}`,
    kind,
    label: kind,
    properties,
    skillCategory: null,
    jobLevel: null,
    searchText: '',
  }
}

describe('property bag readers', () => {
  it('takes the first non-blank string and trims it', () => {
    const record: JsonObject = { blank: '   ', name: '  AI 工程师  ', other: 1 }

    assert.equal(readString(record, ['missing', 'blank', 'name']), 'AI 工程师')
    assert.equal(readString(record, ['blank']), null)
    // 纯数字不是字符串，readString 不该把它当成有值。
    assert.equal(readString(record, ['other']), null)
    assert.equal(readString(null, ['name']), null)
  })

  it('accepts numbers and booleans only through readScalarText', () => {
    const record: JsonObject = { job_id: 4213, published: true, ratio: Number.NaN }

    assert.equal(readScalarText(record, ['job_id']), '4213')
    assert.equal(readScalarText(record, ['published']), 'true')
    // NaN 不是一个可用的标识，必须继续往后找而不是产出 'NaN'。
    assert.equal(readScalarText(record, ['ratio']), null)
  })

  it('parses numeric strings but rejects unparseable ones', () => {
    const record: JsonObject = { confidence: '0.82', level: 'senior', count: -3 }

    assert.equal(readNumber(record, ['confidence']), 0.82)
    assert.equal(readNumber(record, ['level']), null)
    // 计数不接受负数：与其硬凑一个 0，不如如实说「没有」。
    assert.equal(readCount(record, ['count']), null)
    assert.equal(readCount(record, ['confidence']), 0)
  })

  it('merges, trims and de-duplicates string lists', () => {
    const record: JsonObject = {
      evidence_ids: [' e-1 ', 'e-2', '', 7, 'e-1'],
      extra_ids: ['e-2', 'e-3'],
    }

    assert.deepEqual(
      readStringList(record, ['evidence_ids', 'extra_ids']),
      ['e-1', 'e-2', 'e-3'],
    )
    assert.deepEqual(readStringList(record, ['missing']), [])
  })
})

describe('node identifier resolution', () => {
  it('reads each node kind from its own business key', () => {
    assert.equal(
      resolveNodeIdentifier(viewNode('Job', { job_id: 'job-1' })),
      'job-1',
    )
    assert.equal(
      resolveNodeIdentifier(viewNode('Field', { code: 'artificial_intelligence' })),
      'artificial_intelligence',
    )
    assert.equal(
      resolveNodeIdentifier(viewNode('Skill', { skill_id: 'skill-1' })),
      'skill-1',
    )
    assert.equal(
      resolveNodeIdentifier(viewNode('Evidence', { evidence_id: 'ev-1' })),
      'ev-1',
    )
    assert.equal(
      resolveNodeIdentifier(viewNode('Source', { source_id: 'src-1' })),
      'src-1',
    )
  })

  /*
   * 回归：领域投影会把所属岗位的 job_id 一并挂在 Field 节点属性上。旧的通用
   * 键表以 'job_id' 打头、'code' 排第 5，于是这个 Field 节点被解析成岗位 ID，
   * 而下钻回调仍按 node.kind === 'Field' 调用 onOpenField —— 岗位 ID 被当作
   * 领域代码路由出去，用户落到一个不存在的领域页。GraphExplorer 走的是另一条
   * 只看 ['code','field_code'] 的实现，同一个节点因此在两个入口得到不同结果。
   */
  it('never lets a stray job_id hijack a field node identifier', () => {
    const field = viewNode('Field', {
      job_id: 'job-42',
      code: 'artificial_intelligence',
      field_code: 'ai_legacy',
    })

    assert.equal(resolveNodeIdentifier(field), 'artificial_intelligence')
    assert.notEqual(resolveNodeIdentifier(field), 'job-42')
  })

  it('resolves a numeric identifier the projection sent as a number', () => {
    assert.equal(resolveNodeIdentifier(viewNode('Job', { job_id: 4213 })), '4213')
  })

  it('returns null instead of leaking an internal element id', () => {
    assert.equal(resolveNodeIdentifier(viewNode('Field', {})), null)
    assert.equal(
      resolveNodeIdentifier(viewNode('Field', { job_id: 'job-42' })),
      null,
    )
  })

  it('covers every node kind so a new kind cannot fall through silently', () => {
    for (const kind of [...graphNodeKinds, 'Unknown' as const]) {
      assert.ok(
        (nodeIdentifierKeysByKind[kind]?.length ?? 0) > 0,
        `${kind} 缺少标识键序`,
      )
    }
  })
})
