/**
 * 图谱的出入站链接契约。
 *
 * 起因是一个已经在页面上生效的谎言：`graphDetails` 给岗位节点生成的 `jobHref`
 * 其实是 `/app/graphs/jobs/:id`（图谱内的岗位下钻），而 GraphCanvas 把它标成
 * 「打开岗位详情」。用户点完还在图谱里，通往真正岗位详情页
 * （`/app/resources/jobs/:id`）的路整个不存在 —— 图谱是一座孤岛。
 *
 * 这里把两类链接显式分开，名字自带方向：
 * - `getGraph*Href`：入站，别处 → 图谱（下钻，仍在图谱内）。
 * - `get*CatalogHref` / `getMatchDetailHref`：出站，图谱 → 别处（离开图谱）。
 *
 * 所有实现都转发给 `components/navigation/workspaceLocation.ts`，那里是路由解析与
 * 生成的唯一真源；本模块只做方向命名与图谱特有的缺口处理，不自己拼路径。
 */

import {
  getGraphFieldHref as buildGraphFieldHref,
  getGraphJobHref as buildGraphJobHref,
  getGraphSkillHref as buildGraphSkillHref,
  getGraphSnapshotHref as buildGraphSnapshotHref,
  getJobHref,
  getMatchHref,
  getWorkspaceHref,
} from '../../components/navigation/workspaceLocation.ts'

export type GraphLinkDirection = 'inbound' | 'outbound'

/* ------------------------------------------------------------------ *
 * 入站：别处 → 图谱。这些链接落在 /app/graphs 下，点完仍在图谱内。
 * ------------------------------------------------------------------ */

/**
 * 透镜链接现在挂在切片下面。给出 `snapshotId` 就落到那个快照的层级，面包屑
 * 才能一路回溯；给不出来就落到实时切片（`/app/graphs/live/...`），由界面显式
 * 标注「实时数据，非快照」——而不是伪装成某个不存在的快照。
 */
export function getGraphJobHref(jobId: string, snapshotId?: string): string {
  return buildGraphJobHref(jobId, snapshotId)
}

export function getGraphFieldHref(field: string, snapshotId?: string): string {
  return buildGraphFieldHref(field, snapshotId)
}

export function getGraphSnapshotHref(snapshotId: string): string {
  return buildGraphSnapshotHref(snapshotId)
}

/**
 * 技能透镜从路由 v2 起是一个真实层级（`/app/graphs/s/:id/skills/:skillId`），
 * 不再需要借领域图当替身。
 *
 * 但「借领域」这条退路必须留着：只有 skill 的显示名而没有稳定的 skill_id 时，
 * 拼一个 `/skills/<显示名>` 出去等于造一个点下去必然落空的链接。这时退回它
 * 所属的领域图，两者都拿不到就返回 null，让调用点渲染成纯文本。
 */
export function getGraphSkillHref(
  skill: string,
  options: { field?: string | null; skillId?: string | null; snapshotId?: string } = {},
): string | null {
  if (!skill.trim()) return null
  const skillId = options.skillId?.trim()
  if (skillId) return buildGraphSkillHref(skillId, options.snapshotId)
  const field = options.field?.trim()
  return field ? buildGraphFieldHref(field, options.snapshotId) : null
}

/* ------------------------------------------------------------------ *
 * 出站：图谱 → 别处。这些链接会把用户带出 /app/graphs。
 * ------------------------------------------------------------------ */

/** 岗位详情页（资源目录），不是图谱里的岗位下钻。 */
export function getJobsCatalogHref(jobId?: string | null): string {
  const trimmed = jobId?.trim()
  return trimmed ? getJobHref(trimmed) : getWorkspaceHref('jobs')
}

export function getSkillsCatalogHref(): string {
  return getWorkspaceHref('skills')
}

export function getFieldsCatalogHref(): string {
  return getWorkspaceHref('fields')
}

export function getMatchDetailHref(matchId: string): string {
  return getMatchHref(matchId)
}

/** 出站链接的 aria-label 后缀，让读屏用户听得出「这一跳会离开图谱」。 */
export const graphOutboundLabelSuffix = '（离开图谱）'

export function getGraphOutboundAriaLabel(label: string): string {
  return `${label}${graphOutboundLabelSuffix}`
}
