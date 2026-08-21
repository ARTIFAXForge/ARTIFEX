import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  buildFieldGraphSnapshot,
  buildJobGraphSnapshot,
  buildGraphJobsPath,
  selectDefaultField,
} from './graphExplorerLogic.ts'
import type { FieldGraphData, JobGraphData } from './types'

describe('graph explorer pure logic', () => {
  it('prefers the artificial intelligence field for a no-id entry', () => {
    const fields = [
      { code: 'other', display_name: '其他', description: null, status: 'published' as const },
      { code: 'artificial_intelligence', display_name: '人工智能', description: null, status: 'published' as const },
    ]

    assert.equal(selectDefaultField(fields)?.code, 'artificial_intelligence')
    assert.equal(selectDefaultField([]), null)
  })

  it('builds a browseable field snapshot with skill requirement facts', () => {
    const data: FieldGraphData = {
      field: { code: 'artificial_intelligence', display_name: '人工智能' },
      jobs: [{ job_id: 'job-1', name: 'AI 工程师', level: 'senior' }],
      skill_edges: [{
        relationship: {
          job_id: 'job-1',
          type: 'REQUIRES',
          weight: 0.9,
          confidence: 0.8,
          evidence_ids: ['evidence-1'],
        },
        skill: {
          skill_id: 'skill-python',
          name: 'Python',
          category: 'software_development',
        },
      }],
      evidences_by_job: {
        'job-1': [{
          evidence: { evidence_id: 'evidence-1', text_span: 'Python' },
          source: { source_id: 'source-1', name: '岗位描述' },
        }],
      },
    }

    const snapshot = buildFieldGraphSnapshot(data, 'artificial_intelligence')
    const skill = snapshot.nodes.find((node) => node.labels.includes('Skill'))

    assert.equal(snapshot.stats.job_count, 1)
    assert.equal(snapshot.stats.skill_count, 1)
    assert.deepEqual({
      required: skill?.properties.required,
      weight: skill?.properties.weight,
      confidence: skill?.properties.confidence,
      evidence_count: skill?.properties.evidence_count,
    }, {
      required: '必备',
      weight: 0.9,
      confidence: 0.8,
      evidence_count: 1,
    })
    assert.equal(snapshot.edges.some((edge) => edge.rel_type === 'SUPPORTED_BY'), true)
  })

  it('keeps the browse filters in the real jobs query shape', () => {
    assert.equal(buildGraphJobsPath({
      keyword: 'AI 工程师',
      field: 'artificial_intelligence',
      level: 'senior',
    }), '/jobs?page=1&page_size=100&keyword=AI+%E5%B7%A5%E7%A8%8B%E5%B8%88&field=artificial_intelligence&level=senior')
  })

  it('collapses repeated evidence rows with the same evidence_id but preserves same-text evidence with distinct IDs', () => {
    const duplicateEvidence = {
      evidence_id: 'evidence-same',
      text_span: '负责相关数据的采集及录入。',
    }
    const data: JobGraphData = {
      job: { job_id: 'job-1', name: '岗位一' },
      field: null,
      skills: [],
      evidences: [
        {
          evidence: duplicateEvidence,
          source: { source_id: 'source-1', name: '来源一' },
        },
        {
          evidence: duplicateEvidence,
          source: { source_id: 'source-1', name: '来源一' },
        },
        {
          evidence: {
            evidence_id: 'evidence-independent',
            text_span: duplicateEvidence.text_span,
          },
          source: { source_id: 'source-2', name: '来源二' },
        },
      ],
    }

    const snapshot = buildJobGraphSnapshot(data, 'job-1')
    const supportedEdges = snapshot.edges.filter((edge) => edge.rel_type === 'SUPPORTED_BY')
    const sourceEdges = snapshot.edges.filter((edge) => edge.rel_type === 'FROM_SOURCE')

    assert.equal(supportedEdges.length, 2)
    assert.equal(sourceEdges.length, 2)
    assert.equal(snapshot.nodes.filter((node) => node.labels.includes('Evidence')).length, 2)
  })
})
