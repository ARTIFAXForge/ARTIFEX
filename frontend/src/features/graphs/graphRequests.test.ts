import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  buildFieldGraphPath,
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
