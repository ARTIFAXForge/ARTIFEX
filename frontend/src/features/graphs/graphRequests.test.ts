import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  buildFieldGraphPath,
  buildGraphFacetsPath,
  buildGraphFreshnessPath,
  buildGraphNodeNeighborsPath,
  buildGraphNodeSearchPath,
  buildGraphSkillHubPath,
  buildGraphSnapshotPath,
  buildGraphSnapshotsPath,
  buildJobGraphPath,
  buildSnapshotExportPath,
  getSnapshotDownloadFileName,
  serializeSnapshotExport,
} from './graphRequests.ts'
import type { GraphSnapshotExport } from './types.ts'

describe('graph runtime request paths', () => {
  it('encodes dynamic job, field and snapshot identifiers', () => {
    assert.equal(
      buildJobGraphPath(' job/AI 001 '),
      '/graphs/jobs/job%2FAI%20001',
    )
    assert.equal(
      buildFieldGraphPath('人工智能'),
      '/graphs/fields/%E4%BA%BA%E5%B7%A5%E6%99%BA%E8%83%BD',
    )
    assert.equal(
      buildSnapshotExportPath('snapshot/001'),
      '/graphs/snapshots/snapshot%2F001/export',
    )
  })

  it('rejects empty dynamic identifiers before issuing a request', () => {
    assert.throws(() => buildJobGraphPath('   '), /岗位 ID不能为空/)
    assert.throws(() => buildFieldGraphPath(''), /领域代码不能为空/)
    assert.throws(
      () => buildSnapshotExportPath('\n'),
      /快照 ID不能为空/,
    )
  })
})

describe('graph snapshot browser export', () => {
  const snapshot: GraphSnapshotExport = {
    snapshot_id: 'snapshot_001',
    label: '初始快照',
    created_at: '2026-08-07T00:00:00Z',
    nodes: [
      {
        labels: ['Job'],
        properties: { job_id: 'job_001' },
      },
    ],
    edges: [],
    stats: {
      job_count: 1,
      skill_count: 0,
      field_count: 0,
      evidence_count: 0,
      source_count: 0,
      edge_count: 0,
    },
  }

  it('creates a stable local JSON filename', () => {
    assert.equal(
      getSnapshotDownloadFileName(' snapshot/001 '),
      'artifex-graph-snapshot-snapshot_001.json',
    )
  })

  it('serializes the real inline export payload', () => {
    assert.deepEqual(
      JSON.parse(serializeSnapshotExport(snapshot)),
      snapshot,
    )
  })
})

describe('graph snapshot directory request paths', () => {
  it('always sends page and page_size, and keeps the filter key named status', () => {
    assert.equal(
      buildGraphSnapshotsPath(),
      '/graphs/snapshots?page=1&page_size=20',
    )
    assert.equal(
      buildGraphSnapshotsPath({
        page: 3,
        pageSize: 50,
        status: 'failed',
        labelContains: '发布前 快照',
        createdAfter: '2026-08-01T00:00:00Z',
        orderBy: 'edge_count',
        order: 'asc',
      }),
      '/graphs/snapshots?page=3&page_size=50&status=failed' +
        '&label_contains=%E5%8F%91%E5%B8%83%E5%89%8D+%E5%BF%AB%E7%85%A7' +
        '&created_after=2026-08-01T00%3A00%3A00Z' +
        '&order_by=edge_count&order=asc',
    )
  })

  it('drops blank filters instead of sending values the server rejects', () => {
    // 服务端的 min_length=1 会把空串判成 422；「用户清空了输入框」应当等价于
    // 「没有这个过滤条件」，而不是一次注定失败的请求。
    assert.equal(
      buildGraphSnapshotsPath({ labelContains: '   ' }),
      '/graphs/snapshots?page=1&page_size=20',
    )
  })

  it('encodes the snapshot id in detail and delete paths', () => {
    assert.equal(
      buildGraphSnapshotPath(' snapshot/001 '),
      '/graphs/snapshots/snapshot%2F001',
    )
    assert.throws(() => buildGraphSnapshotPath('  '), /快照 ID不能为空/)
  })

  it('adds export paging and sensitive-field includes as repeated keys', () => {
    assert.equal(
      buildSnapshotExportPath('snapshot_001', {
        include: ['evidence_text', 'source_url'],
        part: 'nodes',
        cursor: 'node:42',
        limit: 500,
      }),
      '/graphs/snapshots/snapshot_001/export' +
        '?include=evidence_text&include=source_url' +
        '&part=nodes&cursor=node%3A42&limit=500',
    )
    // 不传参数时形状必须和补齐参数之前完全一致，既有调用点才不会被牵连。
    assert.equal(
      buildSnapshotExportPath('snapshot_001'),
      '/graphs/snapshots/snapshot_001/export',
    )
  })

  it('sends freshness flags only when asked', () => {
    assert.equal(buildGraphFreshnessPath(), '/graphs/freshness')
    assert.equal(
      buildGraphFreshnessPath({ includeFailures: true, failureLimit: 5 }),
      '/graphs/freshness?include_failures=true&failure_limit=5',
    )
  })
})

describe('graph navigation request paths', () => {
  it('repeats list filters instead of comma-joining them', () => {
    // FastAPI 的 list[X] = Query() 只认重复键；逗号拼接会被当成一个取值并被
    // 枚举校验整体拒掉。
    assert.equal(
      buildGraphNodeSearchPath({
        q: 'NLP',
        nodeKinds: ['Job', 'Skill'],
        field: 'artificial_intelligence',
        level: 'senior',
        category: 'data_ai',
        snapshotId: 'snapshot_001',
        page: 2,
        pageSize: 50,
      }),
      '/graphs/nodes?q=NLP&node_kinds=Job&node_kinds=Skill' +
        '&field=artificial_intelligence&level=senior&category=data_ai' +
        '&snapshot_id=snapshot_001&page=2&page_size=50',
    )
  })

  it('encodes the centre node id and forwards the loaded-node exclusions', () => {
    assert.equal(
      buildGraphNodeNeighborsPath('job:job/001', {
        hops: 2,
        limit: 50,
        relTypes: ['REQUIRES'],
        minWeight: 0.5,
        excludeNodeIds: ['job:job_1', 'skill:skill_2'],
        orderBy: 'degree',
      }),
      '/graphs/nodes/job%3Ajob%2F001/neighbors' +
        '?hops=2&limit=50&rel_types=REQUIRES&min_weight=0.5' +
        '&exclude_node_ids=job%3Ajob_1&exclude_node_ids=skill%3Askill_2' +
        '&order_by=degree',
    )
    assert.throws(() => buildGraphNodeNeighborsPath(' '), /节点 ID不能为空/)
  })

  it('refuses to send more excluded nodes than the server accepts', () => {
    const excludeNodeIds = Array.from(
      { length: 501 },
      (_unused, index) => `job:job_${index}`,
    )

    assert.throws(
      () => buildGraphNodeNeighborsPath('job:job_1', { excludeNodeIds }),
      /最多 500 个/,
    )
  })

  it('builds facet and skill hub paths', () => {
    assert.equal(
      buildGraphFacetsPath({
        nodeKinds: ['Job'],
        facets: ['field', 'level'],
        minConfidence: 0.8,
      }),
      '/graphs/facets?node_kinds=Job&min_confidence=0.8' +
        '&facets=field&facets=level',
    )
    assert.equal(
      buildGraphSkillHubPath('skill/nlp', {
        requirement: 'required',
        jobLimit: 10,
        includeEvidence: true,
      }),
      '/graphs/skills/skill%2Fnlp' +
        '?requirement=required&job_limit=10&include_evidence=true',
    )
  })
})
