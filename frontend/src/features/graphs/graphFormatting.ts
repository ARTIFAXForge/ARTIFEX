/**
 * 快照目录与新鲜度徽标共用的取值格式化。
 *
 * 全是纯函数，`node --test` 能直接覆盖，不必拖起 jsdom。
 */

import type {
  GraphFreshnessLevel,
  GraphSnapshotStatus,
  GraphSnapshotSummary,
} from './snapshotTypes.ts'

export const emDash = '—'

/** 快照可以不带标签；列表里必须给它一个名字，否则一整列都是空的。 */
export type GraphLocale = 'zh-CN' | 'en-US'

export function formatSnapshotLabel(
  label: string | null,
  locale: GraphLocale = 'zh-CN',
): string {
  return label?.trim() || (locale === 'en-US' ? 'Untitled snapshot' : '未命名快照')
}

const minute = 60_000
const hour = 60 * minute
const day = 24 * hour

/**
 * 相对时间。
 *
 * 只到「天」为止：再往上（月 / 年）用相对量反而更难判断，超过 30 天直接给日期。
 * `now` 可注入，测试不必去改系统时钟。
 */
export function formatRelativeTime(
  value: string | null | undefined,
  now: Date = new Date(),
  locale: GraphLocale = 'zh-CN',
): string {
  if (!value) return emDash

  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return emDash

  const elapsed = now.getTime() - parsed.getTime()
  // 服务端时钟略快于客户端时，elapsed 会是个小负数；那不是「未来」，是对表误差。
  if (elapsed < minute) return locale === 'en-US' ? 'Just now' : '刚刚'
  if (elapsed < hour) {
    const count = Math.floor(elapsed / minute)
    return locale === 'en-US' ? `${count} min ago` : `${count} 分钟前`
  }
  if (elapsed < day) {
    const count = Math.floor(elapsed / hour)
    return locale === 'en-US' ? `${count} hr ago` : `${count} 小时前`
  }
  if (elapsed < 30 * day) {
    const count = Math.floor(elapsed / day)
    return locale === 'en-US' ? `${count} d ago` : `${count} 天前`
  }

  return parsed.toLocaleDateString(locale, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  })
}

export function formatAbsoluteTime(
  value: string | null | undefined,
  locale: GraphLocale = 'zh-CN',
): string {
  if (!value) return emDash

  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return emDash

  return parsed.toLocaleString(locale, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export type SnapshotCountEntry = {
  key: string
  label: string
  /** 旧快照没有 edge_count；缺失时显示 `—`，不要写 0 —— 那是在替服务端编结论。 */
  value: number | null
}

/** 六个计数固定顺序出现，扫视多行时同一列永远是同一个口径。 */
export function getSnapshotCountEntries(
  summary: GraphSnapshotSummary,
  locale: GraphLocale = 'zh-CN',
): SnapshotCountEntry[] {
  const { stats } = summary

  return [
    { key: 'job', label: locale === 'en-US' ? 'Jobs' : '岗位', value: stats.job_count },
    { key: 'skill', label: locale === 'en-US' ? 'Skills' : '技能', value: stats.skill_count },
    { key: 'field', label: locale === 'en-US' ? 'Fields' : '领域', value: stats.field_count },
    { key: 'evidence', label: locale === 'en-US' ? 'Evidence' : '证据', value: stats.evidence_count },
    { key: 'source', label: locale === 'en-US' ? 'Sources' : '来源', value: stats.source_count },
    { key: 'edge', label: locale === 'en-US' ? 'Relations' : '关系', value: stats.edge_count },
  ]
}

export function formatCount(value: number | null, locale: GraphLocale = 'zh-CN'): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return emDash
  return value.toLocaleString(locale)
}

export const snapshotStatusLabels: Record<GraphSnapshotStatus, string> = {
  ready: '可用',
  building: '构建中',
  failed: '构建失败',
}

/**
 * 状态 → `.rw-pill` 修饰符。刻意不写成 `rw-pill--${status}`：
 * 设计系统里 `--failed` 恰好存在，`--ready` / `--building` 并不存在，
 * 拼出来的类名会静默失效，坏掉的快照和可用快照长得一模一样。
 */
export const snapshotStatusPillModifiers: Record<
  GraphSnapshotStatus,
  string
> = {
  ready: 'rw-pill--success',
  building: 'rw-pill--info',
  failed: 'rw-pill--danger',
}

export const freshnessLabels: Record<GraphFreshnessLevel, string> = {
  fresh: '图与事实源同步',
  lagging: '图落后于事实源',
  degraded: '同步出错',
}

/**
 * 新鲜度 → `.rw-pill` 修饰符。`degraded` 在设计系统里是**警告**色，
 * 但这里的 degraded 意味着「有岗位同步失败，你看到的图缺内容」，
 * 那是错误而不是提醒，所以显式映到 danger。
 */
export const freshnessPillModifiers: Record<GraphFreshnessLevel, string> = {
  fresh: 'rw-pill--success',
  lagging: 'rw-pill--warning',
  degraded: 'rw-pill--danger',
}

/**
 * 「你看的图落后事实源多少」的一句话。
 *
 * 落后量必须同时给版本数和最早待同步时刻：只说「3 个岗位待同步」看不出这是
 * 十秒前的抖动还是积压了两天的故障。
 */
export function describeFreshness(freshness: {
  overall: GraphFreshnessLevel
  pending_count: number
  failed_count: number
  max_revision_lag: number
}, locale: GraphLocale = 'zh-CN'): string {
  if (freshness.overall === 'degraded') {
    if (locale === 'en-US') {
      return `${formatCount(freshness.failed_count, locale)} jobs failed to sync; their latest content is missing from the graph`
    }
    return `${formatCount(freshness.failed_count)} 个岗位同步失败，图上缺少它们的最新内容`
  }

  if (freshness.overall === 'lagging') {
    if (locale === 'en-US') {
      return `${formatCount(freshness.pending_count, locale)} jobs pending, up to ${formatCount(freshness.max_revision_lag, locale)} revisions behind`
    }
    return `${formatCount(freshness.pending_count)} 个岗位待同步，最多落后 ${formatCount(freshness.max_revision_lag)} 个版本`
  }

  return locale === 'en-US'
    ? 'Graph jobs match the PostgreSQL source revisions'
    : '图上的岗位与 PostgreSQL 中的记录同版本'
}

export function formatByteSize(bytes: number | null | undefined): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes)) return emDash
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}
