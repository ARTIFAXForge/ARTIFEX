import type { JobLevel } from './api'

type JobOption<T extends string> = {
  value: T
  label: string
}

const knownJobFieldOptions: JobOption<string>[] = [
  { value: 'artificial_intelligence', label: '人工智能' },
  { value: 'big_data', label: '大数据' },
  { value: 'intelligent_system', label: '智能系统' },
  { value: 'iot', label: '物联网' },
  { value: 'cloud_computing', label: '云计算' },
  { value: 'software_engineering', label: '软件工程' },
]

export const jobLevelOptions: JobOption<JobLevel>[] = [
  { value: 'intern', label: '实习' },
  { value: 'junior', label: '初级' },
  { value: 'intermediate', label: '中级' },
  { value: 'senior', label: '高级' },
  { value: 'expert', label: '专家' },
]

const jobFieldLabels = new Map(
  knownJobFieldOptions.map((option) => [option.value, option.label]),
)
const jobLevelLabels = new Map(
  jobLevelOptions.map((option) => [option.value, option.label]),
)

export function getJobFieldLabel(field: string): string {
  return jobFieldLabels.get(field) ?? field
}

export function getJobLevelLabel(level: string): string {
  return jobLevelLabels.get(level as JobLevel) ?? level
}

export function formatJobPercentage(value: number): string {
  if (!Number.isFinite(value)) {
    return '—'
  }

  return `${Math.round(Math.min(Math.max(value, 0), 1) * 100)}%`
}

export function formatJobTimestamp(
  value: string | null | undefined,
): string {
  if (!value) {
    return '—'
  }

  const date = new Date(value)

  if (Number.isNaN(date.getTime())) {
    return value
  }

  return date.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
}
