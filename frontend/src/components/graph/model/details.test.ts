import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { buildGraphNodeDetail, getGraphNodeDetail } from './details.ts'
import { buildGraphModel } from './buildGraphModel.ts'
import type { GraphSnapshotExport, GraphViewNode } from './graphTypes.ts'

function snapshot(
  nodes: GraphSnapshotExport['nodes'],
  edges: GraphSnapshotExport['edges'],
): GraphSnapshotExport {
  return {
    snapshot_id: 'graph-detail-test',
    label: '节点详情测试',
    created_at: '2026-08-20T00:00:00Z',
    nodes,
    edges,
    stats: {
      job_count: 0,
      skill_count: 0,
      field_count: 0,
      evidence_count: 0,
      source_count: 0,
      edge_count: edges.length,
    },
  }
}

function entryValue(
  detail: ReturnType<typeof getGraphNodeDetail>,
  key: string,
): string {
  const detailEntry = detail.entries.find((item) => item.key === key)
  assert.ok(detailEntry, `missing ${key} detail entry`)
  return detailEntry.value
}

function nodeById(
  nodes: GraphViewNode[],
  id: string,
): GraphViewNode {
  const node = nodes.find((candidate) => candidate.id === id)
  assert.ok(node, `missing ${id}`)
  return node
}

describe('job node details', () => {
  it('derives a job inspector summary from its field and skill relationships', () => {
    const model = buildGraphModel(snapshot(
      [
        {
          element_id: 'job-1',
          labels: ['Job'],
          properties: {
            job_id: 'job/ai-1',
            job_number: 'ART-0021',
            name: 'AI 平台工程师',
            level: 'senior',
            confidence: 0.875,
            field: 'artificial_intelligence',
          },
        },
        {
          element_id: 'field-ai',
          labels: ['Field'],
          properties: {
            code: 'artificial_intelligence',
            display_name: '人工智能',
          },
        },
        {
          element_id: 'skill-python',
          labels: ['Skill'],
          properties: { skill_id: 'python', name: 'Python' },
        },
        {
          element_id: 'skill-rag',
          labels: ['Skill'],
          properties: { skill_id: 'rag', name: 'RAG' },
        },
      ],
      [
        {
          source_element_id: 'job-1',
          target_element_id: 'field-ai',
          relationship_id: 'belongs',
          rel_type: 'BELONGS_TO_FIELD',
          properties: {},
        },
        {
          source_element_id: 'job-1',
          target_element_id: 'skill-python',
          relationship_id: 'requires-1',
          rel_type: 'REQUIRES',
          properties: {},
        },
        {
          source_element_id: 'job-1',
          target_element_id: 'skill-python',
          relationship_id: 'requires-duplicate',
          rel_type: 'REQUIRES',
          properties: {},
        },
        {
          source_element_id: 'job-1',
          target_element_id: 'skill-rag',
          relationship_id: 'prefers',
          rel_type: 'PREFERS',
          properties: {},
        },
      ],
    ))

    const detail = getGraphNodeDetail(nodeById(model.nodes, 'job-1'), model)
    if (detail.kind !== 'Job') throw new Error('expected Job detail')

    assert.equal(detail.title, 'AI 平台工程师')
    assert.equal(detail.jobId, 'job/ai-1')
    assert.equal(detail.jobNumber, 'ART-0021')
    assert.equal(detail.fieldName, '人工智能')
    assert.equal(detail.fieldCode, 'artificial_intelligence')
    assert.equal(detail.level, 'senior')
    assert.equal(detail.confidence, 0.875)
    assert.equal(detail.requiredSkillCount, 1)
    assert.equal(detail.preferredSkillCount, 1)
    assert.equal(detail.jobHref, '/app/graphs/live/jobs/job%2Fai-1')
    assert.equal(entryValue(detail, 'level'), '高级')
    assert.equal(entryValue(detail, 'confidence'), '87.5%')
    assert.equal(entryValue(detail, 'requiredSkillCount'), '1')
    assert.equal(entryValue(detail, 'preferredSkillCount'), '1')
  })
})

describe('skill node details', () => {
  it('counts a skill’s distinct jobs and evidence across snapshot and relation data', () => {
    const model = buildGraphModel(snapshot(
      [
        {
          element_id: 'job-1',
          labels: ['Job'],
          properties: { job_id: 'job-1', name: '岗位一' },
        },
        {
          element_id: 'job-2',
          labels: ['Job'],
          properties: { job_id: 'job-2', name: '岗位二' },
        },
        {
          element_id: 'skill-python',
          labels: ['Skill'],
          properties: {
            skill_id: 'python',
            name: 'Python',
            category: 'software_development',
            evidence_ids: ['evidence-3'],
            evidence_count: 2,
          },
        },
        {
          element_id: 'evidence-1',
          labels: ['Evidence'],
          properties: { evidence_id: 'evidence-1', text_span: 'Python 经验' },
        },
        {
          element_id: 'evidence-4',
          labels: ['Evidence'],
          properties: { evidence_id: 'evidence-4', text_span: 'Python 项目' },
        },
      ],
      [
        {
          source_element_id: 'job-1',
          target_element_id: 'skill-python',
          relationship_id: 'requires-1',
          rel_type: 'REQUIRES',
          properties: { evidence_ids: ['evidence-1', 'evidence-2', 'evidence-2'] },
        },
        {
          source_element_id: 'job-1',
          target_element_id: 'skill-python',
          relationship_id: 'requires-duplicate',
          rel_type: 'REQUIRES',
          properties: {},
        },
        {
          source_element_id: 'job-2',
          target_element_id: 'skill-python',
          relationship_id: 'prefers',
          rel_type: 'PREFERS',
          properties: {},
        },
        {
          source_element_id: 'skill-python',
          target_element_id: 'evidence-4',
          relationship_id: 'direct-support',
          rel_type: 'SUPPORTED_BY',
          properties: {},
        },
      ],
    ))

    const detail = buildGraphNodeDetail(nodeById(model.nodes, 'skill-python'), model)
    if (detail.kind !== 'Skill') throw new Error('expected Skill detail')

    assert.equal(detail.name, 'Python')
    assert.equal(detail.category, 'software_development')
    assert.equal(detail.jobCount, 2)
    assert.equal(detail.evidenceCount, 4)
    assert.equal(entryValue(detail, 'category'), '软件开发')
    assert.equal(entryValue(detail, 'jobCount'), '2')
    assert.equal(entryValue(detail, 'evidenceCount'), '4')
  })
})

describe('field node details', () => {
  it('uses field display names and counts unique directly related jobs', () => {
    const model = buildGraphModel(snapshot(
      [
        {
          element_id: 'field-ai',
          labels: ['Field'],
          properties: {
            code: 'ai/platform',
            display_name: '人工智能平台',
            job_count: 1,
          },
        },
        {
          element_id: 'job-1',
          labels: ['Job'],
          properties: { job_id: 'job-1', name: '岗位一' },
        },
        {
          element_id: 'job-2',
          labels: ['Job'],
          properties: { job_id: 'job-2', name: '岗位二' },
        },
      ],
      [
        {
          source_element_id: 'job-1',
          target_element_id: 'field-ai',
          relationship_id: 'belongs-1',
          rel_type: 'BELONGS_TO_FIELD',
          properties: {},
        },
        {
          source_element_id: 'job-1',
          target_element_id: 'field-ai',
          relationship_id: 'belongs-duplicate',
          rel_type: 'BELONGS_TO_FIELD',
          properties: {},
        },
        {
          source_element_id: 'field-ai',
          target_element_id: 'job-2',
          relationship_id: 'belongs-reversed',
          rel_type: 'BELONGS_TO_FIELD',
          properties: {},
        },
      ],
    ))

    const detail = getGraphNodeDetail(nodeById(model.nodes, 'field-ai'), model)
    if (detail.kind !== 'Field') throw new Error('expected Field detail')

    assert.equal(detail.name, '人工智能平台')
    assert.equal(detail.fieldCode, 'ai/platform')
    assert.equal(detail.jobCount, 2)
    assert.equal(detail.fieldHref, '/app/graphs/live/fields/ai%2Fplatform')
    assert.equal(entryValue(detail, 'jobCount'), '2')
  })
})

describe('evidence node details', () => {
  it('keeps complete evidence text and resolves its source through FROM_SOURCE', () => {
    const fullText = '负责为工作重大项目提供安全解决方案，并维护风险识别与响应流程。'
    const model = buildGraphModel(snapshot(
      [
        {
          element_id: 'evidence-1',
          labels: ['Evidence'],
          properties: { evidence_id: 'evidence-1', text_span: fullText },
        },
        {
          element_id: 'source-1',
          labels: ['Source'],
          properties: { source_id: 'source-1', name: '岗位原始描述' },
        },
      ],
      [{
        source_element_id: 'evidence-1',
        target_element_id: 'source-1',
        relationship_id: 'from-source',
        rel_type: 'FROM_SOURCE',
        properties: {},
      }],
    ))

    const detail = getGraphNodeDetail(nodeById(model.nodes, 'evidence-1'), model)
    if (detail.kind !== 'Evidence') throw new Error('expected Evidence detail')

    assert.equal(detail.text, fullText)
    assert.equal(detail.title, fullText)
    assert.equal(detail.sourceName, '岗位原始描述')
    assert.equal(detail.sourceId, 'source-1')
    assert.equal(entryValue(detail, 'source'), '岗位原始描述')
  })
})

describe('graph node detail fallbacks', () => {
  it('falls back visibly without creating invalid detail routes', () => {
    const model = buildGraphModel(snapshot(
      [
        { element_id: 'job-sparse', labels: ['Job'], properties: {} },
        { element_id: 'field-sparse', labels: ['Field'], properties: {} },
        { element_id: 'evidence-sparse', labels: ['Evidence'], properties: {} },
      ],
      [],
    ))

    const job = getGraphNodeDetail(nodeById(model.nodes, 'job-sparse'), model)
    if (job.kind !== 'Job') throw new Error('expected Job detail')
    assert.equal(job.jobHref, null)
    assert.equal(job.entries.some((item) => item.key === 'jobNumber'), false)
    assert.equal(entryValue(job, 'field'), '未提供')

    const field = getGraphNodeDetail(nodeById(model.nodes, 'field-sparse'), model)
    if (field.kind !== 'Field') throw new Error('expected Field detail')
    assert.equal(field.fieldHref, null)
    assert.equal(entryValue(field, 'fieldCode'), '未提供')

    const evidence = getGraphNodeDetail(nodeById(model.nodes, 'evidence-sparse'), model)
    if (evidence.kind !== 'Evidence') throw new Error('expected Evidence detail')
    assert.equal(evidence.text, '未命名证据')
    assert.equal(entryValue(evidence, 'source'), '未提供')
  })
})
