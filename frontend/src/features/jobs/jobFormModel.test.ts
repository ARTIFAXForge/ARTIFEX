import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import type { ExtractionPayload } from './extractionApi.ts'
import {
  makeJobFormDraftFromExtraction,
  toExtractionPayload,
} from './jobFormModel.ts'

const payload: ExtractionPayload = {
  title: '电商大数据开发工程师',
  field: 'data_engineering',
  level: 'junior',
  definition: {
    text: '参与电商平台大数据体系建设。',
    confidence: 0.9,
    evidence_ids: ['ev_1'],
    evidence_texts: [],
  },
  responsibilities: [{
    text: '参与电商数据工程研发',
    confidence: 0.95,
    evidence_ids: ['ev_1'],
    evidence_texts: [],
  }],
  application_scenarios: [],
  skills: [{
    skill_id: 'skill_sql',
    name: 'SQL',
    required: true,
    weight: 0.8,
    confidence: 0.9,
    evidence_ids: ['ev_1'],
    evidence_texts: [],
    ecosystem_evidence_ids: ['eco_ev_1'],
    ecosystem_skill_candidate_ids: ['ecand_1'],
    category: 'data_engineering',
  }],
  overall_confidence: 0.9,
  warnings: [],
}

describe('job extraction form model', () => {
  it('keeps resolved evidence read-only instead of persisting it as a manual edit', () => {
    const evidenceText = '工作职责：参与电商大数据体系与数据工程研发。'
    const draft = makeJobFormDraftFromExtraction(
      payload,
      '',
      new Map([['ev_1', evidenceText]]),
    )

    assert.deepEqual(draft.definition.linked_evidence_texts, [evidenceText])
    assert.deepEqual(draft.definition.evidence_texts, [])
    assert.deepEqual(draft.responsibilities[0]?.linked_evidence_texts, [evidenceText])
    assert.deepEqual(draft.required_skills[0]?.linked_evidence_texts, [evidenceText])

    const submitted = toExtractionPayload({ ...draft, job_name: `${draft.job_name}2` })

    assert.equal(submitted.title, '电商大数据开发工程师2')
    assert.deepEqual(submitted.definition.evidence_texts, [])
    assert.deepEqual(submitted.responsibilities[0]?.evidence_texts, [])
    assert.deepEqual(submitted.skills[0]?.evidence_texts, [])
    assert.deepEqual(submitted.definition.evidence_ids, ['ev_1'])
    assert.deepEqual(submitted.skills[0]?.ecosystem_evidence_ids, ['eco_ev_1'])
    assert.deepEqual(
      submitted.skills[0]?.ecosystem_skill_candidate_ids,
      ['ecand_1'],
    )
  })

  it('removes a legacy linked-evidence copy while preserving distinct manual evidence', () => {
    const linkedEvidence = '来源中的\n证据原文。'
    const manualEvidence = '人工补充的证据原文。'
    const draft = makeJobFormDraftFromExtraction(
      {
        ...payload,
        definition: {
          ...payload.definition,
          evidence_texts: ['来源中的 证据原文。', manualEvidence],
        },
      },
      '',
      new Map([['ev_1', linkedEvidence]]),
    )

    assert.deepEqual(draft.definition.evidence_texts, [manualEvidence])
    assert.deepEqual(draft.definition.linked_evidence_texts, [linkedEvidence])
    assert.deepEqual(toExtractionPayload(draft).definition.evidence_texts, [manualEvidence])
  })
})
