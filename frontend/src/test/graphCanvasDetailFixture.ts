import type { GraphSnapshotExport } from '../features/graphs/types'

export const snapshot: GraphSnapshotExport = {
  snapshot_id: 'snapshot_canvas_test',
  label: '组件测试',
  created_at: '2026-08-16T01:46:00Z',
  nodes: [
    {
      element_id: 'job-1',
      labels: ['Job'],
      properties: { job_id: 'job_ai_engineer', name: 'AI 应用工程师', level: 'junior' },
    },
    {
      element_id: 'skill-1',
      labels: ['Skill'],
      properties: {
        skill_id: 'skill_python',
        name: 'Python',
        category: 'software_development',
      },
    },
    {
      element_id: 'field-1',
      labels: ['Field'],
      properties: { code: 'artificial_intelligence', display_name: '人工智能' },
    },
    {
      element_id: 'field-2',
      labels: ['Field'],
      properties: { code: 'finance', display_name: '金融' },
    },
  ],
  edges: [
    {
      source_element_id: 'job-1',
      target_element_id: 'skill-1',
      relationship_id: 'edge-1',
      rel_type: 'REQUIRES',
      properties: { weight: 0.9, confidence: 0.75, evidence_ids: ['ev-1', 'ev-2'] },
    },
    {
      source_element_id: 'job-1',
      target_element_id: 'field-1',
      relationship_id: 'edge-2',
      rel_type: 'BELONGS_TO_FIELD',
      properties: {},
    },
    {
      source_element_id: 'skill-1',
      target_element_id: 'field-2',
      relationship_id: 'edge-3',
      rel_type: 'SIMILAR_TO',
      properties: {},
    },
  ],
  stats: {
    job_count: 1,
    skill_count: 1,
    field_count: 2,
    evidence_count: 0,
    source_count: 0,
    edge_count: 3,
  },
}

export const fullEvidenceText = '负责为工作重大项目提供安全解决方案，并维护风险识别与响应流程。'

export const detailSnapshot: GraphSnapshotExport = {
  snapshot_id: 'snapshot_detail_test',
  label: '语义详情测试',
  created_at: '2026-08-20T08:00:00Z',
  nodes: [
    {
      element_id: 'detail-job',
      labels: ['Job'],
      properties: {
        job_id: 'job_detail',
        job_number: 'ART-001',
        name: '安全策略工程师',
        level: 'senior',
        confidence: 0.91,
      },
    },
    {
      element_id: 'detail-field',
      labels: ['Field'],
      properties: { code: 'artificial_intelligence', display_name: '人工智能' },
    },
    {
      element_id: 'detail-skill',
      labels: ['Skill'],
      properties: {
        skill_id: 'skill_security',
        name: '安全策略',
        category: 'software_development',
        evidence_ids: ['detail-evidence'],
      },
    },
    {
      element_id: 'detail-evidence',
      labels: ['Evidence'],
      properties: { evidence_id: 'detail-evidence', text_span: fullEvidenceText },
    },
    {
      element_id: 'detail-source',
      labels: ['Source'],
      properties: { source_id: 'source-detail', name: '岗位原始描述' },
    },
  ],
  edges: [
    {
      source_element_id: 'detail-job',
      target_element_id: 'detail-field',
      relationship_id: 'detail-belongs',
      rel_type: 'BELONGS_TO_FIELD',
      properties: {},
    },
    {
      source_element_id: 'detail-job',
      target_element_id: 'detail-skill',
      relationship_id: 'detail-requires',
      rel_type: 'REQUIRES',
      properties: { evidence_ids: ['detail-evidence'] },
    },
    {
      source_element_id: 'detail-skill',
      target_element_id: 'detail-evidence',
      relationship_id: 'detail-supported',
      rel_type: 'SUPPORTED_BY',
      properties: {},
    },
    {
      source_element_id: 'detail-evidence',
      target_element_id: 'detail-source',
      relationship_id: 'detail-source-edge',
      rel_type: 'FROM_SOURCE',
      properties: {},
    },
  ],
  stats: {
    job_count: 1,
    skill_count: 1,
    field_count: 1,
    evidence_count: 1,
    source_count: 1,
    edge_count: 4,
  },
}
