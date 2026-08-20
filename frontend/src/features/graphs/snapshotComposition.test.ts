import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { buildSnapshotComposition } from './graphAxis.ts'
import type {
  GraphSnapshotEdge,
  GraphSnapshotExport,
  GraphSnapshotNode,
} from './types.ts'

function node(
  elementId: string,
  label: string,
  properties: GraphSnapshotNode['properties'],
): GraphSnapshotNode {
  return {
    element_id: elementId,
    labels: [label],
    properties,
  }
}

function edge(
  relationshipId: string,
  relationType: string,
): GraphSnapshotEdge {
  return {
    source_element_id: 'job-intern',
    target_element_id: 'field-1',
    relationship_id: relationshipId,
    rel_type: relationType,
    properties: {},
  }
}

const mixedSnapshot: GraphSnapshotExport = {
  snapshot_id: 'snapshot_composition',
  label: 'composition fixture',
  created_at: '2026-08-20T00:00:00Z',
  nodes: [
    node('job-intern', 'Job', { job_id: 'job-intern', name: '实习岗位', level: 'intern' }),
    node('job-expert', 'Job', { job_id: 'job-expert', name: '专家岗位', level: 'expert' }),
    node('job-unclassified', 'Job', { job_id: 'job-unclassified', name: '未分级岗位' }),
    node('field-1', 'Field', { code: 'field-1', display_name: '领域' }),
    node('skill-software-1', 'Skill', { skill_id: 'skill-software-1', name: '开发 1', category: 'software_development' }),
    node('skill-software-2', 'Skill', { skill_id: 'skill-software-2', name: '开发 2', category: 'software_development' }),
    node('skill-data-1', 'Skill', { skill_id: 'skill-data-1', name: '数据 1', category: 'data_ai' }),
    node('skill-data-2', 'Skill', { skill_id: 'skill-data-2', name: '数据 2', category: 'data_ai' }),
    node('skill-people', 'Skill', { skill_id: 'skill-people', name: '协作', category: 'interpersonal' }),
    node('skill-custom', 'Skill', { skill_id: 'skill-custom', name: '自定义', category: 'custom_stack' }),
    node('skill-uncategorized', 'Skill', { skill_id: 'skill-uncategorized', name: '未分类' }),
    node('evidence-1', 'Evidence', { evidence_id: 'evidence-1', text_span: '证据' }),
    node('source-1', 'Source', { source_id: 'source-1', name: '来源' }),
    node('unknown-1', 'UnmappedLabel', { name: '未知节点' }),
  ],
  edges: [
    edge('edge-requires-1', 'REQUIRES'),
    edge('edge-requires-2', 'REQUIRES'),
    edge('edge-custom', 'CUSTOM_RELATION'),
    edge('edge-empty', '   '),
  ],
  // 故意与数组不一致：落地页必须以完整 nodes / edges 为准。
  stats: {
    job_count: 99,
    skill_count: 99,
    field_count: 99,
    evidence_count: 99,
    source_count: 99,
    edge_count: 99,
  },
}

function distributionSum(
  items: ReturnType<typeof buildSnapshotComposition>['nodeTypes']['items'],
): number {
  return items.reduce((total, item) => total + item.count, 0)
}

describe('snapshot composition', () => {
  it('reconciles all four distributions from the full snapshot arrays', () => {
    const original = structuredClone(mixedSnapshot)
    const composition = buildSnapshotComposition(mixedSnapshot, {
      technologyLimit: 2,
    })

    assert.equal(composition.nodeTypes.total, 14)
    assert.deepEqual(
      composition.nodeTypes.items.map(({ label, count }) => [label, count]),
      [
        ['岗位', 3],
        ['领域', 1],
        ['技能', 7],
        ['证据', 1],
        ['来源', 1],
        ['未知', 1],
      ],
    )

    assert.equal(composition.technologies.total, 7)
    assert.equal(composition.technologies.distinctCount, 5)
    assert.deepEqual(
      composition.technologies.items.map(({ label, count }) => [label, count]),
      [
        ['软件开发', 2],
        ['数据与人工智能', 2],
        ['其他技术栈', 2],
        ['未分类', 1],
      ],
    )

    assert.deepEqual(
      composition.jobLevels.items.map(({ label, count }) => [label, count]),
      [['实习', 1], ['专家', 1], ['未分级', 1]],
    )
    assert.equal(composition.relationTypes.total, 4)
    assert.equal(
      composition.relationTypes.items.find((item) => item.label === '必备技能')?.count,
      2,
    )
    assert.equal(
      composition.relationTypes.items.find((item) => item.label === 'CUSTOM_RELATION')?.count,
      1,
    )
    assert.equal(
      composition.relationTypes.items.find((item) => item.label === '未知关系')?.count,
      1,
    )

    for (const distribution of Object.values(composition)) {
      assert.equal(distributionSum(distribution.items), distribution.total)
      assert.equal(
        distribution.items.every((item) => Number.isFinite(item.share)),
        true,
      )
      assert.ok(Math.abs(
        distribution.items.reduce((total, item) => total + item.share, 0) - 1,
      ) < Number.EPSILON * 8)
    }
    assert.deepEqual(mixedSnapshot, original)
  })

  it('keeps Top N ordering deterministic when input arrays are reversed', () => {
    const reversed: GraphSnapshotExport = {
      ...mixedSnapshot,
      nodes: [...mixedSnapshot.nodes].reverse(),
      edges: [...mixedSnapshot.edges].reverse(),
    }

    assert.deepEqual(
      buildSnapshotComposition(reversed, { technologyLimit: 2 }),
      buildSnapshotComposition(mixedSnapshot, { technologyLimit: 2 }),
    )
  })

  it('returns four finite empty distributions without dividing by zero', () => {
    const emptySnapshot: GraphSnapshotExport = {
      snapshot_id: 'snapshot_empty',
      label: null,
      created_at: '2026-08-20T00:00:00Z',
      nodes: [],
      edges: [],
      stats: {
        job_count: 0,
        skill_count: 0,
        field_count: 0,
        evidence_count: 0,
        source_count: 0,
        edge_count: 0,
      },
    }

    const composition = buildSnapshotComposition(emptySnapshot, {
      technologyLimit: Number.NaN,
    })

    assert.deepEqual(Object.keys(composition), [
      'nodeTypes',
      'technologies',
      'jobLevels',
      'relationTypes',
    ])
    for (const distribution of Object.values(composition)) {
      assert.equal(distribution.total, 0)
      assert.equal(distribution.distinctCount, 0)
      assert.deepEqual(distribution.items, [])
    }
  })
})
