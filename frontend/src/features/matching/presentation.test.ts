import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { describe, it } from 'node:test'

import {
  formatScore,
  normalizeCandidateSkills,
  validateCandidateSkills,
} from './presentation.ts'

const developmentPlanStyles = readFileSync(
  new URL('./DevelopmentPlanPage.css', import.meta.url),
  'utf8',
)

describe('matching presentation', () => {
  it('keeps the learning-path checkbox on the workbench palette', () => {
    assert.match(developmentPlanStyles, /development-auto-budget input\s*\{[^}]*accent-color:\s*var\(--n-700\)/)
  })

  it('formats bounded percentages', () => {
    assert.equal(formatScore(0.756), '76%')
    assert.equal(formatScore(-1), '0%')
    assert.equal(formatScore(2), '100%')
  })

  it('normalizes manual skills without sending empty fields', () => {
    assert.deepEqual(normalizeCandidateSkills([
      {
        rowId: 'one',
        skillId: ' skill_python ',
        skillName: ' Python ',
        source: 'project_experience',
        proficiencyLevel: ' 熟练 ',
        yearsExperience: '2.5',
        evidence: ' 数据管道项目 ',
      },
      {
        rowId: 'two',
        skillId: '',
        skillName: '',
        source: 'skills',
        proficiencyLevel: '',
        yearsExperience: '',
        evidence: '',
      },
    ]), [{
      skill_id: 'skill_python',
      skill_name: 'Python',
      proficiency_level: '熟练',
      years_experience: 2.5,
      evidence: '数据管道项目',
      source: 'project_experience',
    }])
  })

  it('requires a skill ID or name for every non-empty row', () => {
    assert.equal(validateCandidateSkills([]), '请至少添加一项候选人技能。')
    assert.equal(validateCandidateSkills([{
      rowId: 'one',
      skillId: '',
      skillName: '',
      source: 'work_experience',
      proficiencyLevel: '',
      yearsExperience: '',
      evidence: '只有证据',
    }]), '每项技能至少填写技能 ID 或技能名称。')
  })

  it('rejects invalid experience years', () => {
    assert.equal(validateCandidateSkills([{
      rowId: 'one',
      skillId: 'skill_python',
      skillName: '',
      source: 'skills',
      proficiencyLevel: '',
      yearsExperience: '-1',
      evidence: '',
    }]), '技能经验年限必须是大于或等于 0 的数字。')
  })
})
