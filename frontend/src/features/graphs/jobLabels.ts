/**
 * 岗位在图谱侧栏里的展示文案。
 *
 * 单独成模块只是为了让面包屑和岗位列表共用同一份「未命名岗位 / 未归类领域」
 * 兜底，两边各写一份的话，同一个岗位在两处会显示成两个名字。
 */

import { jobLevelLabels } from './graphAxis.ts'
import type { JobSummary } from '../jobs/api.ts'

export function jobTitle(job: JobSummary): string {
  return job.job_name || '未命名岗位'
}

export function jobMeta(job: JobSummary): string {
  const field = job.field || '未归类领域'
  const level = jobLevelLabels[job.level] ?? job.level
  return `${field} · ${level} · 置信度 ${Math.round(job.confidence * 100)}%`
}
