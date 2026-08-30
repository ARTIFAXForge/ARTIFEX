import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  countExtractionDiff,
  describeExtractionDiffCounts,
  extractionDiffVersion,
  formatExtractionDiffValue,
  getExtractionDiffFieldLabel,
  getExtractionDiffSkillFieldLabel,
  isEmptyExtractionDiff,
  parseExtractionDiff,
} from './extractionDiff.ts'

/** 与 `artifex/extraction/revisions.py::build_diff` 的真实输出同形。 */
const serverDiff = {
  version: extractionDiffVersion,
  changes: [
    { path: '/level', operation: 'replace', before: 'junior', after: 'senior' },
    {
      path: '/definition',
      operation: 'replace',
      before: { text: '旧定义', confidence: 0.7, evidence_ids: [] },
      after: { text: '新定义', confidence: 0.9, evidence_ids: ['ev_1'] },
    },
    { path: '/warnings', operation: 'add', after: ['证据不足'] },
  ],
  skills: {
    added: [
      {
        skill_id: 'skill_rag',
        name: 'RAG',
        required: true,
        weight: 0.8,
        confidence: 0.91,
      },
    ],
    removed: [
      {
        skill_id: 'skill_jquery',
        name: 'jQuery',
        required: false,
        weight: 0.2,
        confidence: 0.4,
      },
    ],
    updated: [
      {
        skill_id: 'skill_python',
        changes: [
          { path: '/weight', operation: 'replace', before: 0.6, after: 0.95 },
          { path: '/required', operation: 'replace', before: false, after: true },
        ],
      },
    ],
  },
}

describe('parseExtractionDiff', () => {
  it('turns the opaque server payload into a renderable diff', () => {
    const diff = parseExtractionDiff(serverDiff)

    assert.ok(diff)
    assert.equal(diff.changes.length, 3)
    assert.equal(diff.skills.added[0]?.name, 'RAG')
    assert.equal(diff.skills.removed[0]?.name, 'jQuery')
    assert.equal(diff.skills.updated[0]?.changes.length, 2)
    assert.equal(isEmptyExtractionDiff(diff), false)
  })

  it('refuses a payload from a diff version this build does not know', () => {
    assert.equal(
      parseExtractionDiff({ ...serverDiff, version: 'extraction-diff/2.0' }),
      null,
    )
  })

  it('returns null for the first revision, which has no predecessor', () => {
    assert.equal(parseExtractionDiff(null), null)
    assert.equal(parseExtractionDiff(undefined), null)
  })

  it('drops malformed entries instead of rendering a broken row', () => {
    const diff = parseExtractionDiff({
      version: extractionDiffVersion,
      changes: [
        { path: '/title', operation: 'replace', before: 'a', after: 'b' },
        { path: '/title', operation: 'explode' },
        { operation: 'add', after: 'no path' },
        'not an object',
      ],
      skills: {
        added: [{ name: 'missing id' }],
        removed: 'not an array',
        updated: [{ skill_id: 'skill_x', changes: [] }],
      },
    })

    assert.ok(diff)
    assert.equal(diff.changes.length, 1)
    assert.equal(diff.skills.added.length, 0)
    assert.equal(diff.skills.removed.length, 0)
    // 一条没有任何可展示变更的「已修改」记录只会让读者困惑。
    assert.equal(diff.skills.updated.length, 0)
  })

  it('keeps an empty-but-valid diff distinguishable from an absent one', () => {
    const diff = parseExtractionDiff({
      version: extractionDiffVersion,
      changes: [],
      skills: { added: [], removed: [], updated: [] },
    })

    assert.ok(diff)
    assert.equal(isEmptyExtractionDiff(diff), true)
  })

  it('falls back to the skill id when the server omits a display name', () => {
    const diff = parseExtractionDiff({
      version: extractionDiffVersion,
      changes: [],
      skills: { added: [{ skill_id: 'skill_kv' }], removed: [], updated: [] },
    })

    assert.equal(diff?.skills.added[0]?.name, 'skill_kv')
    assert.equal(diff?.skills.added[0]?.required, false)
  })
})

describe('extraction diff labels', () => {
  it('translates machine paths into the field names the form uses', () => {
    assert.equal(getExtractionDiffFieldLabel('/application_scenarios'), '应用场景')
    assert.equal(getExtractionDiffSkillFieldLabel('/weight'), '权重')
  })

  it('degrades to the raw path for a field this build has not seen', () => {
    assert.equal(getExtractionDiffFieldLabel('/brand_new_field'), 'brand_new_field')
  })
})

describe('formatExtractionDiffValue', () => {
  it('renders each payload shape the diff can carry', () => {
    assert.equal(formatExtractionDiffValue(null), '（空）')
    assert.equal(formatExtractionDiffValue(true), '是')
    assert.equal(formatExtractionDiffValue(false), '否')
    assert.equal(formatExtractionDiffValue(3), '3')
    assert.equal(formatExtractionDiffValue(0.9512), '0.95')
    assert.equal(formatExtractionDiffValue([]), '（空）')
    assert.equal(formatExtractionDiffValue(['a', 'b']), '2 项')
    assert.equal(formatExtractionDiffValue({ text: '  岗位定义  ' }), '岗位定义')
    assert.equal(formatExtractionDiffValue({ other: 1 }), '（结构化内容）')
  })

  it('truncates long text so one changed sentence cannot flood the panel', () => {
    const formatted = formatExtractionDiffValue('长'.repeat(200))
    assert.equal(formatted.length, 81)
    assert.ok(formatted.endsWith('…'))
  })
})

describe('describeExtractionDiffCounts', () => {
  it('summarises what changed without repeating the prose summary', () => {
    const counts = countExtractionDiff(parseExtractionDiff(serverDiff)!)

    assert.deepEqual(counts, {
      addedSkills: 1,
      removedSkills: 1,
      updatedSkills: 1,
      changedFields: 3,
    })
    assert.equal(
      describeExtractionDiffCounts(counts),
      '技能 +1 -1 ~1 · 字段 3 处',
    )
  })

  it('says nothing at all when nothing changed', () => {
    assert.equal(
      describeExtractionDiffCounts({
        addedSkills: 0,
        removedSkills: 0,
        updatedSkills: 0,
        changedFields: 0,
      }),
      '',
    )
  })
})
