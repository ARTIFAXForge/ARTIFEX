import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  getSkillStatusLabel,
  skillStatusOrder,
  sortSkillsByLifecycle,
} from './skillPresentation.ts'

describe('skill library status presentation', () => {
  it('exposes only archived and published filters in product order', () => {
    assert.deepEqual(skillStatusOrder, ['archived', 'published'])
  })

  it('keeps archived skills after all current skills without mutating input', () => {
    const skills = Object.freeze([
      Object.freeze({ name: '旧技能', status: 'archived' }),
      Object.freeze({ name: 'Python', status: 'published' }),
      Object.freeze({ name: 'SQL', status: 'published' }),
    ])

    const sorted = sortSkillsByLifecycle(skills)

    assert.deepEqual(
      sorted.map((skill) => skill.name),
      ['Python', 'SQL', '旧技能'],
    )
    assert.notEqual(sorted, skills)
    assert.equal(skills[0].name, '旧技能')
  })

  it('does not expose an unknown backend status code', () => {
    assert.equal(getSkillStatusLabel('future_stage'), '未知状态')
  })
})
