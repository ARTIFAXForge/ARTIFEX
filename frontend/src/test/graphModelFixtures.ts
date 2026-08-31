/**
 * 内核测试共用的快照与模型构造器。
 * 放在被测目录内，测试拆成多个文件后仍然只有一份 fixture 定义。
 */

import { buildGraphModel } from '../components/graph/model/buildGraphModel.ts'
import type { GraphModel, GraphSnapshotExport } from '../components/graph/model/graphTypes.ts'

export function graphSnapshotFixture(
  overrides: Partial<GraphSnapshotExport> = {},
): GraphSnapshotExport {
  return {
    snapshot_id: 'snapshot_test',
    label: null,
    created_at: '2026-08-15T00:00:00Z',
    nodes: [
      {
        element_id: 'n1',
        labels: ['Job'],
        properties: { job_id: 'job_ai', name: 'AI 应用工程师', level: 'junior' },
      },
      {
        element_id: 'n2',
        labels: ['Skill'],
        properties: { skill_id: 'skill_python', name: 'Python', category: 'software_development' },
      },
      {
        element_id: 'n3',
        labels: ['Skill'],
        properties: { skill_id: 'skill_rag', name: 'RAG', category: 'data_ai' },
      },
      {
        element_id: 'n4',
        labels: ['Field'],
        properties: { code: 'artificial_intelligence', display_name: '人工智能' },
      },
    ],
    edges: [
      { source_element_id: 'n1', target_element_id: 'n2', relationship_id: 'r1', rel_type: 'REQUIRES', properties: { weight: 0.9 } },
      { source_element_id: 'n1', target_element_id: 'n3', relationship_id: 'r2', rel_type: 'PREFERS', properties: { weight: 0.6 } },
      { source_element_id: 'n1', target_element_id: 'n4', relationship_id: 'r3', rel_type: 'BELONGS_TO_FIELD', properties: {} },
    ],
    stats: {
      job_count: 1, skill_count: 2, field_count: 1,
      evidence_count: 0, source_count: 0, edge_count: 3,
    },
    ...overrides,
  }
}

export function fieldWithJobsSnapshot(jobCount: number): GraphSnapshotExport {
  return graphSnapshotFixture({
    nodes: [
      {
        element_id: 'field-root',
        labels: ['Field'],
        properties: { code: 'ai', display_name: '人工智能' },
      },
      ...Array.from({ length: jobCount }, (_, index) => ({
        element_id: `job-${String(index).padStart(2, '0')}`,
        labels: ['Job'],
        properties: {
          job_id: `job-${String(index).padStart(2, '0')}`,
          name: `岗位 ${String(index).padStart(2, '0')}`,
        },
      })),
    ],
    edges: Array.from({ length: jobCount }, (_, index) => ({
      source_element_id: `job-${String(index).padStart(2, '0')}`,
      target_element_id: 'field-root',
      relationship_id: `field-edge-${index}`,
      rel_type: 'BELONGS_TO_FIELD',
      properties: {},
    })),
  })
}

export function progressiveSnapshot(): GraphSnapshotExport {
  return graphSnapshotFixture({
    nodes: [
      {
        element_id: 'field-root',
        labels: ['Field'],
        properties: { code: 'ai', display_name: '人工智能' },
      },
      {
        element_id: 'job-1',
        labels: ['Job'],
        properties: { job_id: 'job-1', name: 'AI 工程师' },
      },
      {
        element_id: 'skill-1',
        labels: ['Skill'],
        properties: {
          skill_id: 'skill-1',
          name: 'Python',
        },
      },
      {
        element_id: 'evidence-1',
        labels: ['Evidence'],
        properties: { evidence_id: 'evidence-1', text_span: '熟练使用 Python' },
      },
      {
        element_id: 'evidence-2',
        labels: ['Evidence'],
        properties: { evidence_id: 'evidence-2', text_span: '不属于该技能' },
      },
      {
        element_id: 'source-1',
        labels: ['Source'],
        properties: { source_id: 'source-1', name: '岗位描述' },
      },
    ],
    edges: [
      {
        source_element_id: 'job-1',
        target_element_id: 'field-root',
        relationship_id: 'edge-field',
        rel_type: 'BELONGS_TO_FIELD',
        properties: {},
      },
      {
        source_element_id: 'job-1',
        target_element_id: 'skill-1',
        relationship_id: 'edge-skill',
        rel_type: 'REQUIRES',
        properties: { evidence_ids: ['evidence-1'] },
      },
      {
        source_element_id: 'job-1',
        target_element_id: 'evidence-1',
        relationship_id: 'edge-evidence-1',
        rel_type: 'SUPPORTED_BY',
        properties: { skill_id: 'skill-1' },
      },
      {
        source_element_id: 'job-1',
        target_element_id: 'evidence-2',
        relationship_id: 'edge-evidence-2',
        rel_type: 'SUPPORTED_BY',
        properties: { skill_id: 'other-skill' },
      },
      {
        source_element_id: 'evidence-1',
        target_element_id: 'source-1',
        relationship_id: 'edge-source',
        rel_type: 'FROM_SOURCE',
        properties: {},
      },
    ],
  })
}

export function denseNebulaModel(nodeCount: number): GraphModel {
  const nodes = Array.from({ length: nodeCount }, (_, index) => ({
    element_id: `nebula-${index}`,
    labels: ['Skill'],
    properties: {
      skill_id: `skill_${index}`,
      name: `技能 ${index}`,
    },
  }))
  return buildGraphModel(graphSnapshotFixture({ nodes, edges: [] }))
}

export function evenlyConnectedNebulaModel(nodeCount: number, edgeCount: number): GraphModel {
  const nodes = Array.from({ length: nodeCount }, (_, index) => ({
    element_id: `connected-nebula-${index}`,
    labels: ['Skill'],
    properties: {
      skill_id: `connected_skill_${index}`,
      name: `均匀技能 ${index}`,
    },
  }))
  const edges = Array.from({ length: edgeCount }, (_, index) => {
    const sourceIndex = index % nodeCount
    const hop = Math.floor(index / nodeCount) + 1
    return {
      source_element_id: `connected-nebula-${sourceIndex}`,
      target_element_id: `connected-nebula-${(sourceIndex + hop) % nodeCount}`,
      relationship_id: `connected-edge-${index}`,
      rel_type: 'SIMILAR_TO',
      properties: {},
    }
  })
  return buildGraphModel(graphSnapshotFixture({ nodes, edges }))
}
