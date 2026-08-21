import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  extractionChangeGroupLabels,
  extractionPathLabels,
  formatExtractionDiffValue,
  getExtractionDiff,
  getExtractionPathLabel,
  getScalarChanges,
  getSkillChanges,
  hasExtractionDiffChanges,
} from './extractionDiff.ts'

describe('extraction diff presentation helpers', () => {
  const diff = {
    version: '1',
    changes: [
      { path: '/title', operation: 'replace' as const, before: '旧', after: '新' },
    ],
    skills: {
      added: [
        {
          skill_id: 'skill_new',
          name: '新能力',
          required: true,
          weight: 0.8,
          confidence: 0.9,
          evidence_ids: ['ev_1'],
          category: null,
        },
      ],
      removed: [],
      updated: [],
    },
  }

  it('keeps backend diff groups and scalar changes separate', () => {
    assert.deepEqual(getExtractionDiff({ diff_from_previous: diff }), diff)
    assert.deepEqual(getScalarChanges(diff), diff.changes)
    assert.deepEqual(getSkillChanges(diff), diff.skills)
    assert.equal(extractionChangeGroupLabels.added, '新增能力项')
    assert.equal(hasExtractionDiffChanges(diff), true)
  })

  it('maps known paths and preserves unknown paths', () => {
    assert.equal(getExtractionPathLabel('/title'), extractionPathLabels['/title'])
    assert.equal(getExtractionPathLabel('/weight'), '能力权重')
    assert.equal(getExtractionPathLabel('/future'), '/future')
  })

  it('formats values without hiding structured changes', () => {
    assert.equal(formatExtractionDiffValue(undefined), '—')
    assert.equal(formatExtractionDiffValue(0.86), '86%')
    assert.match(formatExtractionDiffValue(['职责一']), /职责一/)
  })

  it('handles the first revision without a diff', () => {
    assert.equal(getExtractionDiff({ diff_from_previous: null }), null)
    assert.deepEqual(getScalarChanges(null), [])
    assert.deepEqual(getSkillChanges(null), {
      added: [],
      removed: [],
      updated: [],
    })
    assert.equal(hasExtractionDiffChanges(null), false)
    assert.equal(
      hasExtractionDiffChanges({
        version: 'extraction-diff/1.0',
        changes: [],
        skills: { added: [], removed: [], updated: [] },
      }),
      false,
    )
  })
})
