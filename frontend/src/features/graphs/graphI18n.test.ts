import test from 'node:test'
import assert from 'node:assert/strict'

import {
  graphJobLevelLabel,
  graphSkillCategoryLabel,
} from './graphI18n.ts'

test('graph distribution fallbacks remain readable in English', () => {
  assert.equal(
    graphSkillCategoryLabel('__other_technologies__', '其他技术栈', true),
    'Other technologies',
  )
  assert.equal(
    graphSkillCategoryLabel('__unknown__', '未分类', true),
    'Uncategorized',
  )
  assert.equal(
    graphJobLevelLabel('__unknown__', '未分级', true),
    'Unclassified',
  )
})
