import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  buildSkillsListPath,
  validateCreateSkillForm,
  validateMergeSkillsForm,
} from './skillLogic.ts'

describe('skills API path builder', () => {
  it('builds the runtime list path with stable pagination defaults', () => {
    assert.equal(buildSkillsListPath(), '/skills?page=1&page_size=20')
  })

  it('encodes every supported runtime filter', () => {
    assert.equal(
      buildSkillsListPath({
        page: 3,
        pageSize: 50,
        keyword: '  大模型 工程  ',
        category: 'ai_application',
        status: 'published',
      }),
      '/skills?page=3&page_size=50&keyword=%E5%A4%A7%E6%A8%A1%E5%9E%8B+%E5%B7%A5%E7%A8%8B&category=ai_application&status=published',
    )
  })
})

describe('skill form validation', () => {
  it('normalizes a create request without inventing empty optional fields', () => {
    assert.deepEqual(
      validateCreateSkillForm({
        skillName: ' Python ',
        category: 'programming_language',
        description: ' ',
        aliasesText: 'Py\nPython 3',
      }),
      {
        valid: true,
        input: {
          skill_name: 'Python',
          category: 'programming_language',
          aliases: ['Py', 'Python 3'],
        },
      },
    )
  })

  it('rejects duplicate aliases before submitting', () => {
    const result = validateCreateSkillForm({
      skillName: 'Python',
      category: 'programming_language',
      description: '',
      aliasesText: 'Py, Py',
    })

    assert.equal(result.valid, false)
    if (!result.valid) {
      assert.match(result.errors.aliases ?? '', /不能重复/)
    }
  })

  it('requires distinct merge sources and an explicit reason', () => {
    const result = validateMergeSkillsForm({
      targetSkillId: 'skill_python',
      mergedSkillIdsText: 'skill_python skill_py',
      reason: '',
    })

    assert.equal(result.valid, false)
    if (!result.valid) {
      assert.match(result.errors.mergedSkillIds ?? '', /不能同时/)
      assert.match(result.errors.reason ?? '', /原因/)
    }
  })

  it('normalizes a valid merge payload', () => {
    assert.deepEqual(
      validateMergeSkillsForm({
        targetSkillId: ' skill_python ',
        mergedSkillIdsText: 'skill_py,\nskill_python3',
        reason: '统一同义技能',
      }),
      {
        valid: true,
        input: {
          target_skill_id: 'skill_python',
          merged_skill_ids: ['skill_py', 'skill_python3'],
          reason: '统一同义技能',
        },
      },
    )
  })
})
