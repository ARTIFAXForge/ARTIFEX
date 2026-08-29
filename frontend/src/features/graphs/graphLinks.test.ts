import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  getFieldsCatalogHref,
  getGraphFieldHref,
  getGraphJobHref,
  getGraphOutboundAriaLabel,
  getGraphSkillHref,
  getGraphSnapshotHref,
  getJobsCatalogHref,
  getMatchDetailHref,
  getSkillsCatalogHref,
} from './graphLinks.ts'

describe('graph inbound links', () => {
  it('keeps drill-down links inside /app/graphs and says which slice they read', () => {
    // 没有快照上下文时落到实时切片，而不是伪装成某个不存在的快照。
    assert.equal(getGraphJobHref('job_001'), '/app/graphs/live/jobs/job_001')
    assert.equal(getGraphFieldHref('ai'), '/app/graphs/live/fields/ai')
    assert.equal(
      getGraphSnapshotHref('snapshot_001'),
      '/app/graphs/s/snapshot_001',
    )
  })

  it('nests a lens under its snapshot so the breadcrumb can walk back', () => {
    assert.equal(
      getGraphJobHref('job_001', 'snapshot_001'),
      '/app/graphs/s/snapshot_001/jobs/job_001',
    )
    assert.equal(
      getGraphFieldHref('ai', 'snapshot_001'),
      '/app/graphs/s/snapshot_001/fields/ai',
    )
  })

  it('escapes identifiers that would otherwise break the path', () => {
    assert.equal(
      getGraphJobHref('job/AI 001'),
      '/app/graphs/live/jobs/job%2FAI%20001',
    )
    assert.equal(
      getGraphFieldHref('人工智能'),
      '/app/graphs/live/fields/%E4%BA%BA%E5%B7%A5%E6%99%BA%E8%83%BD',
    )
  })
})

describe('graph skill entry point', () => {
  it('uses the real skill lens when a stable skill id exists', () => {
    assert.equal(
      getGraphSkillHref('PyTorch', { skillId: 'skill_1', snapshotId: 'snap_1' }),
      '/app/graphs/s/snap_1/skills/skill_1',
    )
    // skill_id 优先于领域退路：领域图只是没有 id 时的次优落点。
    assert.equal(
      getGraphSkillHref('PyTorch', { skillId: 'skill_1', field: 'ai' }),
      '/app/graphs/live/skills/skill_1',
    )
  })

  it('falls back to the field graph that actually contains the skill', () => {
    assert.equal(
      getGraphSkillHref('PyTorch', { field: 'ai' }),
      '/app/graphs/live/fields/ai',
    )
  })

  it('refuses to invent a skill route when no identifier exists', () => {
    // 只有显示名时拼 /skills/<显示名> 等于造一个点下去必然落空的链接。
    // 宁可返回 null 让调用点渲染成纯文本。
    assert.equal(getGraphSkillHref('PyTorch'), null)
    assert.equal(getGraphSkillHref('PyTorch', { field: '  ' }), null)
    assert.equal(getGraphSkillHref('   ', { field: 'ai' }), null)
  })
})

describe('graph outbound links', () => {
  it('leaves the graph for the real job detail page', () => {
    // 这正是本模块存在的理由：图谱内的 jobHref 是 /app/graphs/jobs/:id，
    // 而「打开岗位详情」应当落在资源目录下。
    assert.equal(getJobsCatalogHref('job_001'), '/app/resources/jobs/job_001')
    assert.notEqual(getJobsCatalogHref('job_001'), getGraphJobHref('job_001'))
  })

  it('falls back to the catalog root when no identifier is available', () => {
    assert.equal(getJobsCatalogHref(), '/app/resources/jobs')
    assert.equal(getJobsCatalogHref(null), '/app/resources/jobs')
    assert.equal(getJobsCatalogHref('  '), '/app/resources/jobs')
  })

  it('exposes the remaining cross-module destinations', () => {
    assert.equal(getSkillsCatalogHref(), '/app/resources/skills')
    assert.equal(getFieldsCatalogHref(), '/app/resources/fields')
    assert.equal(
      getMatchDetailHref('match/001'),
      '/app/analysis/matches/match%2F001',
    )
  })

  it('marks outbound links for screen readers', () => {
    assert.equal(
      getGraphOutboundAriaLabel('打开岗位详情'),
      '打开岗位详情（离开图谱）',
    )
  })
})
