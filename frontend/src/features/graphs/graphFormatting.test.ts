import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  describeFreshness,
  emDash,
  formatByteSize,
  formatCount,
  formatRelativeTime,
  formatSnapshotLabel,
  freshnessPillModifiers,
  getSnapshotCountEntries,
  snapshotStatusPillModifiers,
} from './graphFormatting.ts'
import type { GraphSnapshotSummary } from './snapshotTypes.ts'

const now = new Date('2026-08-29T12:00:00Z')

const summary: GraphSnapshotSummary = {
  snapshot_id: 'snapshot_001',
  label: null,
  status: 'ready',
  created_at: '2026-08-29T09:30:00Z',
  rebuild_started_at: null,
  rebuild_completed_at: null,
  rebuild_duration_ms: null,
  rebuild_performed: false,
  stats: {
    job_count: 12,
    skill_count: 340,
    field_count: 4,
    evidence_count: 980,
    source_count: 7,
    edge_count: null,
  },
  created_by: 'user_1',
}

describe('snapshot labels and counts', () => {
  it('names an unlabelled snapshot instead of leaving the column blank', () => {
    assert.equal(formatSnapshotLabel(null), '未命名快照')
    assert.equal(formatSnapshotLabel('   '), '未命名快照')
    assert.equal(formatSnapshotLabel(' 发布前 '), '发布前')
  })

  it('shows a dash for a count the snapshot never recorded', () => {
    // 旧快照没有 edge_count。渲染成 0 就是替服务端编了一个「这张图没有边」的结论。
    const entries = getSnapshotCountEntries(summary)

    assert.deepEqual(
      entries.map((entry) => entry.label),
      ['岗位', '技能', '领域', '证据', '来源', '关系'],
    )
    assert.equal(formatCount(entries[5]!.value), emDash)
    assert.equal(formatCount(entries[0]!.value), '12')
  })

  it('maps every snapshot status to a pill modifier that really exists', () => {
    // `rw-pill--ready` / `rw-pill--building` 在设计系统里并不存在，拼接出来的
    // 类名会静默失效，坏掉的快照会和可用快照长得一模一样。
    assert.deepEqual(Object.values(snapshotStatusPillModifiers), [
      'rw-pill--success',
      'rw-pill--info',
      'rw-pill--danger',
    ])
  })

  it('formats payload sizes without pretending to know a missing one', () => {
    assert.equal(formatByteSize(512), '512 B')
    assert.equal(formatByteSize(2048), '2.0 KB')
    assert.equal(formatByteSize(5 * 1024 * 1024), '5.0 MB')
    assert.equal(formatByteSize(null), emDash)
  })
})

describe('relative time', () => {
  it('buckets by minute, hour and day', () => {
    assert.equal(formatRelativeTime('2026-08-29T11:59:30Z', now), '刚刚')
    assert.equal(formatRelativeTime('2026-08-29T11:30:00Z', now), '30 分钟前')
    assert.equal(formatRelativeTime('2026-08-29T09:30:00Z', now), '2 小时前')
    assert.equal(formatRelativeTime('2026-08-26T12:00:00Z', now), '3 天前')
  })

  it('treats a slightly future timestamp as clock skew, not as the future', () => {
    assert.equal(formatRelativeTime('2026-08-29T12:00:20Z', now), '刚刚')
  })

  it('falls back to a dash for missing or unparsable values', () => {
    assert.equal(formatRelativeTime(null, now), emDash)
    assert.equal(formatRelativeTime('not-a-date', now), emDash)
  })
})

describe('freshness copy', () => {
  it('says how far behind the graph is, not just that it is behind', () => {
    assert.equal(
      describeFreshness({
        overall: 'lagging',
        pending_count: 3,
        failed_count: 0,
        max_revision_lag: 2,
      }),
      '3 个岗位待同步，最多落后 2 个版本',
    )
    assert.match(
      describeFreshness({
        overall: 'degraded',
        pending_count: 3,
        failed_count: 2,
        max_revision_lag: 5,
      }),
      /2 个岗位同步失败/,
    )
    assert.equal(
      describeFreshness({
        overall: 'fresh',
        pending_count: 0,
        failed_count: 0,
        max_revision_lag: 0,
      }),
      '图上的岗位与 PostgreSQL 中的记录同版本',
    )
  })

  it('paints degraded as an error, not as the design system warning', () => {
    // 设计系统里 `rw-pill--degraded` 是警告色，但这里的 degraded 意味着
    // 「图上缺了内容」，那是错误。
    assert.equal(freshnessPillModifiers.degraded, 'rw-pill--danger')
    assert.equal(freshnessPillModifiers.lagging, 'rw-pill--warning')
    assert.equal(freshnessPillModifiers.fresh, 'rw-pill--success')
  })
})
