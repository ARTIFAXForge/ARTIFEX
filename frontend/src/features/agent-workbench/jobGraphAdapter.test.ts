import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import type { JobGraphData } from '../graphs/types.ts'
import { adaptJobGraph, JOB_GRAPH_SNAPSHOT_ID } from './jobGraphAdapter.ts'

const producedAt = '2026-08-29T02:00:00.000Z'

function graph(overrides: Partial<JobGraphData> = {}): JobGraphData {
  return {
    job: { job_id: 'job_1', name: '大模型推理优化工程师', level: 'P6' },
    field: { code: 'ai', display_name: '人工智能' },
    skills: [
      {
        relationship: { edge_id: 'edge_1', type: 'REQUIRES', weight: 0.9 },
        skill: { skill_id: 'sk_1', name: 'vLLM', category: 'software_development' },
      },
      {
        relationship: { edge_id: 'edge_2', type: 'PREFERS', weight: 0.4 },
        skill: { skill_id: 'sk_2', name: 'MLIR', category: 'software_development' },
      },
    ],
    evidences: [
      {
        evidence: { evidence_id: 'ev_1', text_span: '负责推理链路优化' },
        source: { source_id: 'src_1', name: '招聘站 A' },
      },
    ],
    ...overrides,
  }
}

describe('job graph adapter', () => {
  it('projects every returned node and relationship exactly once', () => {
    const { snapshot, droppedNodeCount } = adaptJobGraph(graph(), producedAt)

    assert.equal(snapshot.snapshot_id, JOB_GRAPH_SNAPSHOT_ID)
    assert.equal(snapshot.created_at, producedAt)
    assert.equal(droppedNodeCount, 0)
    assert.deepEqual(
      snapshot.nodes.map((node) => [node.element_id, node.labels[0]]),
      [
        ['job:job_1', 'Job'],
        ['field:ai', 'Field'],
        ['skill:sk_1', 'Skill'],
        ['skill:sk_2', 'Skill'],
        ['evidence:ev_1', 'Evidence'],
        ['source:src_1', 'Source'],
      ],
    )
    assert.deepEqual(
      snapshot.edges.map((edge) => edge.rel_type),
      ['BELONGS_TO_FIELD', 'REQUIRES', 'PREFERS', 'SUPPORTED_BY', 'FROM_SOURCE'],
    )
    assert.deepEqual(snapshot.stats, {
      job_count: 1,
      skill_count: 2,
      field_count: 1,
      evidence_count: 1,
      source_count: 1,
      edge_count: 5,
    })
  })

  it('keeps every edge endpoint resolvable so no relationship is dropped', () => {
    const { snapshot } = adaptJobGraph(graph(), producedAt)
    const ids = new Set(snapshot.nodes.map((node) => node.element_id))

    for (const edge of snapshot.edges) {
      assert.ok(ids.has(edge.source_element_id), edge.relationship_id)
      assert.ok(ids.has(edge.target_element_id), edge.relationship_id)
    }
    assert.equal(
      new Set(snapshot.edges.map((edge) => edge.relationship_id)).size,
      snapshot.edges.length,
    )
  })

  it('collapses the repeated evidence rows one job cites for several skills', () => {
    /*
     * read_job_evidences.cypher returns one row per SUPPORTED_BY relationship,
     * and the projection writes one per (skill edge, evidence) pair — so the
     * same evidence legitimately arrives more than once.
     */
    const { snapshot } = adaptJobGraph(
      graph({
        evidences: [
          {
            evidence: { evidence_id: 'ev_1', text_span: '一段证据' },
            source: { source_id: 'src_1', name: '招聘站 A' },
          },
          {
            evidence: { evidence_id: 'ev_1', text_span: '一段证据' },
            source: { source_id: 'src_1', name: '招聘站 A' },
          },
        ],
      }),
      producedAt,
    )

    assert.equal(
      snapshot.nodes.filter((node) => node.element_id === 'evidence:ev_1').length,
      1,
    )
    assert.equal(snapshot.stats.evidence_count, 1)
    assert.equal(
      snapshot.edges.filter((edge) => edge.rel_type === 'SUPPORTED_BY').length,
      1,
    )
  })

  it('does not relabel an unrecognised requirement type as a required skill', () => {
    const { snapshot } = adaptJobGraph(
      graph({
        skills: [
          {
            relationship: { edge_id: 'edge_x' },
            skill: { skill_id: 'sk_1', name: 'vLLM' },
          },
        ],
      }),
      producedAt,
    )

    const skillEdge = snapshot.edges.find(
      (edge) => edge.target_element_id === 'skill:sk_1',
    )
    assert.equal(skillEdge?.rel_type, 'RELATED_TO')
  })

  it('reports nodes it had to drop instead of drawing a graph missing them', () => {
    const { snapshot, droppedNodeCount } = adaptJobGraph(
      graph({
        field: { display_name: '缺少 code 的领域' },
        skills: [
          {
            relationship: { edge_id: 'edge_1', type: 'REQUIRES' },
            skill: { name: '缺少 skill_id 的技能' },
          },
        ],
        evidences: [
          { evidence: { text_span: '缺少 evidence_id' }, source: null },
        ],
      }),
      producedAt,
    )

    assert.equal(droppedNodeCount, 3)
    assert.deepEqual(
      snapshot.nodes.map((node) => node.element_id),
      ['job:job_1'],
    )
    assert.deepEqual(snapshot.edges, [])
  })

  it('returns an empty snapshot when the job itself has no identifier', () => {
    const { snapshot, droppedNodeCount } = adaptJobGraph(
      graph({ job: { name: '无标识岗位' } }),
      producedAt,
    )

    assert.deepEqual(snapshot.nodes, [])
    assert.deepEqual(snapshot.edges, [])
    assert.equal(snapshot.stats.job_count, 0)
    assert.equal(droppedNodeCount, 1)
  })
})
