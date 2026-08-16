import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, it } from 'node:test'

import {
  getSkillCategoryLabel,
  skillCategoryOrder,
} from './skillPresentation.ts'

const backendEnumPath = fileURLToPath(
  new URL('../../../../backend/src/artifex/models/enums.py', import.meta.url),
)
const contractPath = fileURLToPath(
  new URL('../../../../contracts/api/openapi.yaml', import.meta.url),
)

function parseBackendCategories(source: string): string[] {
  const block = /class SkillCategory\(StrEnum\):\n((?: {4}[A-Z_]+ = "[^"]+"\n)+)/
    .exec(source)
  assert.ok(block, '未能在后端源码中找到 SkillCategory 枚举')
  return [...block[1].matchAll(/ {4}[A-Z_]+ = "([^"]+)"/g)].map(
    ([, value]) => value,
  )
}

function parseContractCategories(source: string): string[] {
  const block = /\n {4}SkillCategory:\n {6}type: string\n {6}enum:\n((?: {8}- \S+\n)+)/
    .exec(source)
  assert.ok(block, '未能在 OpenAPI 中找到 SkillCategory 枚举')
  return [...block[1].matchAll(/ {8}- (\S+)/g)].map(([, value]) => value)
}

describe('skill category taxonomy', () => {
  it('mirrors the backend SkillCategory enum', (t) => {
    if (!existsSync(backendEnumPath)) {
      t.skip('后端源码不在此检出中，跳过分类一致性校验')
      return
    }

    const backend = parseBackendCategories(
      readFileSync(backendEnumPath, 'utf8').replace(/\r\n/g, '\n'),
    )

    assert.deepEqual(
      [...skillCategoryOrder].sort(),
      [...backend].sort(),
      '前端技能分类与后端枚举不一致',
    )
  })

  it('mirrors the SkillCategory schema in the published contract', (t) => {
    if (!existsSync(contractPath)) {
      t.skip('契约文件不在此检出中，跳过分类一致性校验')
      return
    }

    const contract = parseContractCategories(
      readFileSync(contractPath, 'utf8').replace(/\r\n/g, '\n'),
    )

    assert.deepEqual(
      [...skillCategoryOrder].sort(),
      [...contract].sort(),
      '前端技能分类与 OpenAPI 契约不一致',
    )
  })

  it('labels every category without falling back to the unknown text', () => {
    for (const category of skillCategoryOrder) {
      const label = getSkillCategoryLabel(category)
      assert.ok(label.length > 0, category)
      assert.ok(
        !label.startsWith('未知分类'),
        `分类 ${category} 缺少中文标签`,
      )
    }
  })

  it('still reports unknown values honestly', () => {
    assert.equal(
      getSkillCategoryLabel('programming_language'),
      '未知分类（programming_language）',
    )
    assert.equal(getSkillCategoryLabel(''), '未知分类（空值）')
  })
})
