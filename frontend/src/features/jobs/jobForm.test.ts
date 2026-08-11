import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { parseJobSkillInputs, serializeJobSkillInputs } from './jobForm.ts'

describe('job skill relation form', () => {
  it('keeps real evidence identifiers in a valid relation', () => {
    const value = parseJobSkillInputs(
      '[{"skill_id":"skill_python","weight":0.8,"confidence":0.9,"evidence_ids":["ev_1"]}]',
      '必需技能',
    )
    assert.deepEqual(value, [
      {
        skill_id: 'skill_python',
        weight: 0.8,
        confidence: 0.9,
        evidence_ids: ['ev_1'],
      },
    ])
  })

  it('rejects relations without evidence', () => {
    assert.throws(
      () =>
        parseJobSkillInputs(
          '[{"skill_id":"skill_python","weight":0.8,"confidence":0.9,"evidence_ids":[]}]',
          '必需技能',
        ),
      /至少一个真实 evidence_id/,
    )
  })

  it('rejects non-string skill identifiers without throwing a type error', () => {
    for (const skillId of [42, true]) {
      assert.throws(
        () =>
          parseJobSkillInputs(
            JSON.stringify([
              {
                skill_id: skillId,
                weight: 0.8,
                confidence: 0.9,
                evidence_ids: ['ev_1'],
              },
            ]),
            '必需技能',
          ),
        /缺少 skill_id/,
      )
    }
  })

  it('serializes runtime skill data without display-only names', () => {
    assert.equal(
      serializeJobSkillInputs([
        {
          skill_id: 'skill_python',
          skill_name: 'Python',
          weight: 0.8,
          confidence: 0.9,
          evidence_ids: ['ev_1'],
        },
      ]),
      '[\n  {\n    "skill_id": "skill_python",\n    "weight": 0.8,\n    "confidence": 0.9,\n    "evidence_ids": [\n      "ev_1"\n    ]\n  }\n]',
    )
  })
})
